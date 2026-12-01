"""Build the style vectors for the current season's players.

    uv run python -m app.similarity.build

Runs after every FPL ingest (npm run api:ingest chains it). Every build is a
full rebuild, because the z-scores depend on the whole position group. The
inputs and settings are fingerprinted:
- same fingerprint as the current version: nothing is written;
- a fingerprint an older version already has: that version becomes current;
- otherwise a new version and its vectors are written and made current in
  the same transaction, so readers never see a half-built version.
Older versions are kept, so an answer can be traced to the build it came from.
Every player not given a vector is counted by reason.
"""

import logging
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import (
    PlayerSeasonStats,
    PlayerSeasonTotals,
    PlayerStyleVector,
    Season,
    StyleVectorVersion,
)
from app.similarity.vectors import (
    BUILDER_VERSION,
    CLIP,
    METRICS,
    MIN_MINUTES,
    WEIGHTS,
    PlayerInput,
    fingerprint,
    per90s,
    reference,
    zscores,
)
from app.valuation.features import previous_label

log = logging.getLogger("similarity.build")


@dataclass
class Inputs:
    window: list[str]
    players: list[PlayerInput] = field(default_factory=list)
    skipped: Counter = field(default_factory=Counter)


def read_inputs(session: Session) -> Inputs:
    """Window totals for every current-season player, by the current-season
    position (the current-club row's). Players with a null count in the
    window are skipped, never treated as 0."""
    current = session.scalar(select(Season).where(Season.is_current))
    if current is None:
        raise RuntimeError("no current season")
    prev_label = previous_label(current.label)
    rows: dict[int, list[PlayerSeasonStats]] = defaultdict(list)
    for r in session.scalars(
        select(PlayerSeasonStats).where(PlayerSeasonStats.season_id == current.id)
    ):
        rows[r.player_id].append(r)
    prev = {
        t.player_id: t
        for t in session.scalars(
            select(PlayerSeasonTotals)
            .join(Season, Season.id == PlayerSeasonTotals.season_id)
            .where(Season.label == prev_label)
        )
    }
    out = Inputs(window=[prev_label, current.label])
    for pid, player_rows in sorted(rows.items()):
        position = next((r for r in player_rows if r.is_current_club), player_rows[0]).position
        parts = [*player_rows, *([prev[pid]] if pid in prev else [])]
        if any(getattr(p, m) is None for p in parts for m in METRICS):
            out.skipped["defensive_counts_missing"] += 1
            continue
        out.players.append(
            PlayerInput(
                player_id=pid,
                position=position.value,
                minutes_window=sum(p.minutes for p in parts),
                minutes_current=sum(r.minutes for r in player_rows),
                totals={m: sum(getattr(p, m) for p in parts) for m in METRICS},
            )
        )
    return out


def build(session: Session) -> dict:
    inputs = read_inputs(session)
    fp = fingerprint(inputs.players, inputs.window)
    existing = session.scalar(
        select(StyleVectorVersion).where(StyleVectorVersion.input_fingerprint == fp)
    )
    if existing is not None:
        if existing.is_current:
            return {"version_id": existing.id, "written": 0, "status": "unchanged"}
        make_current(session, existing)
        return {"version_id": existing.id, "written": 0, "status": "restored_earlier_version"}

    skipped = Counter(inputs.skipped)
    eligible: dict[str, list[PlayerInput]] = defaultdict(list)
    for p in inputs.players:
        if p.position == "GK":
            skipped["goalkeeper"] += 1
        elif p.minutes_window < MIN_MINUTES:
            skipped[f"under_{MIN_MINUTES}_minutes"] += 1
        else:
            eligible[p.position].append(p)

    refs = {pos: reference([per90s(p) for p in group]) for pos, group in eligible.items()}
    version = StyleVectorVersion(
        built_at=datetime.now(UTC),
        is_current=False,
        builder_version=BUILDER_VERSION,
        window_seasons=inputs.window,
        metrics=list(METRICS),
        weights={pos: list(w) for pos, w in WEIGHTS.items()},
        clip=CLIP,
        min_minutes=MIN_MINUTES,
        reference=refs,
        input_fingerprint=fp,
        counts={
            "vectors": {pos: len(group) for pos, group in sorted(eligible.items())},
            "skipped": dict(sorted(skipped.items())),
        },
    )
    session.add(version)
    session.flush()
    vectors = []
    for pos, group in eligible.items():
        for p in group:
            rate = per90s(p)
            z = zscores(rate, refs[pos], WEIGHTS[pos])
            vectors.append(
                PlayerStyleVector(
                    version_id=version.id,
                    player_id=p.player_id,
                    position=pos,
                    minutes_window=p.minutes_window,
                    minutes_current=p.minutes_current,
                    per90=rate,
                    z=dict(zip(METRICS, z, strict=True)),
                    embedding=z,
                )
            )
    session.add_all(vectors)
    session.flush()
    make_current(session, version)
    return {"version_id": version.id, "written": len(vectors), "status": "built", **version.counts}


def make_current(session: Session, version: StyleVectorVersion) -> None:
    session.execute(
        update(StyleVectorVersion).where(StyleVectorVersion.is_current).values(is_current=False)
    )
    session.flush()
    version.is_current = True
    session.flush()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    with SessionLocal() as session, session.begin():
        log.info("style vectors: %s", build(session))


if __name__ == "__main__":
    main()
