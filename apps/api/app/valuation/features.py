"""The valuation feature table: one row per player per season, built only from
data available before that season's snapshot date.

    uv run python -m app.valuation.features            # row counts and missing shares

For feature season S (e.g. "2024-25") the snapshot is D = 30 June after S
ends (2025-06-30). Every source query takes D (or D of the season before) as
an explicit bound:
- totals: season S and S-1 only (both ended before D); no S-1 row in a
  loaded season means 0 league minutes, and an unloaded S-1 means unknown;
- previous value: the latest valuation on or before D(S-1);
- contract: the contract on record at D, i.e. the latest capture in
  `player_contract_snapshots` dated on or before D (and signed by then).
  The current contract (`player_contracts`) is never used: whether it was
  signed before D depends on renewals and transfers after D, so even its
  missingness would leak. With no capture before D the feature is missing;
  history starts with the first monthly profiles run (2026-11-30);
- target (not a feature): the latest valuation in (D - 60 days, D].

Two attributes are treated as fixed, and are the only inputs not bounded by D:
birth date (used for age at D) and position (stored only for the current
season; assumed unchanged). They're listed in STATIC with that reason, and
the leakage test checks that everything else ignores data after D.
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from math import log

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.metrics import PER90_MIN_MINUTES, per90
from app.models import (
    Player,
    PlayerContractSnapshot,
    PlayerMarketValue,
    PlayerSeasonStats,
    PlayerSeasonTotals,
    Season,
)

FIRST_FEATURE_SEASON = "2022-23"  # FPL has xG, xA and starts from 2022-23
TARGET_WINDOW = timedelta(days=60)  # the post-season May/June revaluation wave
SEASON_MINUTES = 38 * 90
POSITIONS = ("GK", "DEF", "MID", "FWD")

# The model sees exactly these columns, in this order.
FEATURES: tuple[str, ...] = (
    "age",
    "pos_gk",
    "pos_def",
    "pos_mid",
    "pos_fwd",
    "minutes",
    "minutes_share",
    "starts",
    "goals_p90",
    "assists_p90",
    "xg_p90",
    "xa_p90",
    "xgc_p90",
    "goals_conceded_p90",
    "clean_sheets_p90",
    "saves_p90",
    "minutes_prev",
    "contract_years_left",
    "contract_known",
    "log_prev_value",  # the with_prev model only
)
# Inputs not bounded by the snapshot date, and why that's acceptable.
STATIC = {
    "age": "birth date is a fixed fact; age is measured at the snapshot date",
    "pos_gk": "position is stored only for the current season; assumed unchanged",
    "pos_def": "same as pos_gk",
    "pos_mid": "same as pos_gk",
    "pos_fwd": "same as pos_gk",
}
PER90 = {
    "goals_p90": "goals",
    "assists_p90": "assists",
    "xg_p90": "xg",
    "xa_p90": "xa",
    "xgc_p90": "xg_conceded",
    "goals_conceded_p90": "goals_conceded",
    "clean_sheets_p90": "clean_sheets",
    "saves_p90": "saves",
}


def snapshot_date(label: str) -> date:
    """ "2024-25" -> 2025-06-30."""
    return date(int(label[:4]) + 1, 6, 30)


def previous_label(label: str) -> str:
    start = int(label[:4]) - 1
    return f"{start}-{(start + 1) % 100:02d}"


def years_between(a: date, b: date) -> float:
    return (b - a).days / 365.25


def contract_years_left(expires_on: date | None, signed_on: date | None, d: date) -> float | None:
    """Years left at D, only when the contract was signed on or before D:
    the expiry stored today may be a renewal signed later."""
    if expires_on is None or signed_on is None or signed_on > d:
        return None
    return max(years_between(d, expires_on), 0.0)


@dataclass
class FeatureRow:
    player_id: int
    season: str
    snapshot: date
    features: dict[str, float | None]
    target_value_id: int | None  # the valuation the model will be scored against
    target_value_eur: int | None
    prev_value_id: int | None


@dataclass
class FeatureTable:
    season: str
    snapshot: date
    rows: list[FeatureRow] = field(default_factory=list)
    skipped: Counter = field(default_factory=Counter)


def latest_values(session: Session, *, after: date | None, upto: date):
    """Per player, the latest valuation dated in (after, upto]."""
    stmt = (
        select(PlayerMarketValue)
        .where(PlayerMarketValue.valued_on <= upto)
        .ext(distinct_on(PlayerMarketValue.player_id))
        .order_by(PlayerMarketValue.player_id, PlayerMarketValue.valued_on.desc())
    )
    if after is not None:
        stmt = stmt.where(PlayerMarketValue.valued_on > after)
    return {v.player_id: v for v in session.scalars(stmt)}


def contracts_at(session: Session, d: date) -> dict[int, PlayerContractSnapshot]:
    """Per player, the latest contract capture dated on or before D."""
    stmt = (
        select(PlayerContractSnapshot)
        .where(PlayerContractSnapshot.captured_on <= d)
        .ext(distinct_on(PlayerContractSnapshot.player_id))
        .order_by(PlayerContractSnapshot.player_id, PlayerContractSnapshot.captured_on.desc())
    )
    return {c.player_id: c for c in session.scalars(stmt)}


def totals(session: Session, label: str) -> dict[int, PlayerSeasonTotals]:
    return {
        t.player_id: t
        for t in session.scalars(
            select(PlayerSeasonTotals).join(Season).where(Season.label == label)
        )
    }


def positions(session: Session) -> dict[int, str]:
    """Static: the current season's position (the current-club row wins)."""
    rows = session.execute(
        select(PlayerSeasonStats.player_id, PlayerSeasonStats.position)
        .join(Season, Season.id == PlayerSeasonStats.season_id)
        .where(Season.is_current)
        .order_by(PlayerSeasonStats.player_id, PlayerSeasonStats.is_current_club)
    )
    return {pid: pos.value for pid, pos in rows}


def build(session: Session, label: str, *, require_target: bool = True) -> FeatureTable:
    """require_target=False keeps rows with no post-season value (target None),
    for scoring current players; training always requires one."""
    d = snapshot_date(label)
    prev_label = previous_label(label)
    d_prev = snapshot_date(prev_label)
    table = FeatureTable(label, d)

    season_totals = totals(session, label)
    prev_totals = totals(session, prev_label)
    targets = latest_values(session, after=d - TARGET_WINDOW, upto=d)
    prev_values = latest_values(session, after=None, upto=d_prev)
    position = positions(session)
    players = {p.id: p for p in session.scalars(select(Player))}
    contracts = contracts_at(session, d)

    for pid, t in sorted(season_totals.items()):
        if t.minutes < PER90_MIN_MINUTES:
            table.skipped["under_270_minutes"] += 1
            continue
        target = targets.get(pid)
        if target is None and require_target:
            table.skipped["no_post_season_value"] += 1
            continue
        player = players[pid]
        pos = position.get(pid)
        prev = prev_values.get(pid)
        contract = contracts.get(pid)
        years_left = contract_years_left(
            contract.expires_on if contract else None,
            contract.signed_on if contract else None,
            d,
        )
        f: dict[str, float | None] = {
            "age": years_between(player.birth_date, d) if player.birth_date else None,
            **{f"pos_{p.lower()}": (None if pos is None else float(pos == p)) for p in POSITIONS},
            "minutes": float(t.minutes),
            "minutes_share": t.minutes / SEASON_MINUTES,
            "starts": None if t.starts is None else float(t.starts),
            **{
                name: (None if getattr(t, col) is None else per90(getattr(t, col), t.minutes))
                for name, col in PER90.items()
            },
            # history_past lists every league season a current player played, so
            # no row in a loaded season is 0 league minutes; unknown only when
            # that season isn't loaded at all.
            "minutes_prev": (
                float(prev_totals[pid].minutes)
                if pid in prev_totals
                else (0.0 if prev_totals else None)
            ),
            "contract_years_left": years_left,
            "contract_known": float(years_left is not None),
            "log_prev_value": log(prev.value_eur) if prev and prev.value_eur > 0 else None,
        }
        assert tuple(f) == FEATURES
        table.rows.append(
            FeatureRow(
                pid,
                label,
                d,
                f,
                target.id if target else None,
                target.value_eur if target else None,
                prev.id if prev else None,
            )
        )
    return table


def completed_seasons(session: Session) -> list[str]:
    """Feature seasons: from FIRST_FEATURE_SEASON (earlier seasons only supply
    minutes_prev), with stored totals and a snapshot date that has passed."""
    labels = session.scalars(
        select(Season.label).join(PlayerSeasonTotals).distinct().order_by(Season.label)
    )
    return [
        lab for lab in labels if lab >= FIRST_FEATURE_SEASON and snapshot_date(lab) <= date.today()
    ]


def missing_shares(rows: list[FeatureRow]) -> dict[str, float]:
    n = len(rows)
    return {f: (sum(r.features[f] is None for r in rows) / n if n else 0.0) for f in FEATURES}


def main() -> None:
    with SessionLocal() as session:
        tables = [build(session, lab) for lab in completed_seasons(session)]
    for t in tables:
        print(f"{t.season} (snapshot {t.snapshot}): {len(t.rows)} rows; skipped {dict(t.skipped)}")
    rows = [r for t in tables for r in t.rows]
    print(f"\nmissing share per feature (all {len(rows)} rows):")
    by_season = {t.season: missing_shares(t.rows) for t in tables}
    print(f"  {'feature':22}" + "".join(f"{s:>9}" for s in by_season) + f"{'all':>9}")
    overall = missing_shares(rows)
    for f in FEATURES:
        cells = "".join(f"{by_season[s][f]:>9.1%}" for s in by_season)
        print(f"  {f:22}{cells}{overall[f]:>9.1%}")


if __name__ == "__main__":
    main()
