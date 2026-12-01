"""Load contract signing dates from the self-hosted Transfermarkt API.

    uv run python -m app.ingest.transfermarkt_profiles            # reuse today's cache
    uv run python -m app.ingest.transfermarkt_profiles --refresh
    uv run python -m app.ingest.transfermarkt_profiles --from-cache 2026-11-30

A scheduled job only (monthly is enough: contracts change rarely). Same
permission, local-only address, throttle and backoff as
app.ingest.transfermarkt_api, whose fetcher it reuses. No router imports it.

For every player linked to Transfermarkt, `/players/{id}/profile` gives the
club they joined and when (`club.joined`), the contract expiry
(`club.contractExpires`) and the last renewal (`club.lastContractRenewal`).
Each response is cached untouched under data/raw/transfermarkt-api-profiles/<date>/
before parsing. The contract row is upserted with `signed_on` = the later of
joined and renewed, so the valuation features can tell whether the expiry was
already known at a past snapshot date. Only a changed value rewrites a row,
and the frozen bulk load never overwrites a contract written here.

Each run also stores every profile's main and other positions in
`player_positions` (current only, rewritten only when they change), and
appends the contracts to `player_contract_snapshots`, dated with
the day they were fetched and never overwritten, so the contract on record
at a past date can be read back later. `--from-cache DAY` reloads a day's
cached responses without any request (it stops if one is missing), so
history comes only from what was actually fetched that day.
"""

import argparse
import json
import logging
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import SessionLocal
from app.ingest.transfermarkt import LIVE_DATASET, SOURCE, parse_date, upsert_changed
from app.ingest.transfermarkt_api import DEFAULT_DELAY, Fetcher, check_local, write_manifest
from app.models import (
    PlayerContract,
    PlayerContractSnapshot,
    PlayerPosition,
    PlayerSourceId,
    SourceSnapshot,
)

log = logging.getLogger("ingest.transfermarkt_profiles")

CACHE_ROOT = Path(__file__).resolve().parents[2] / "data" / "raw" / "transfermarkt-api-profiles"


class CacheMiss(Exception):
    """--from-cache needed a response that wasn't cached that day."""


def refuse(request: httpx.Request) -> httpx.Response:
    raise CacheMiss(f"{request.url.path} isn't in that day's cache")


@dataclass
class Profiles:
    day: date  # when the responses were fetched: the capture date of the contracts
    folder: Path
    bodies: dict[str, dict | None]  # Transfermarkt id -> profile (None: 404)
    stats: dict[str, int] = field(default_factory=dict)


def linked_ids(session: Session) -> dict[str, int]:
    """Transfermarkt id -> our player id, for every linked player."""
    return {
        s.external_id: s.player_id
        for s in session.scalars(
            select(PlayerSourceId)
            .where(PlayerSourceId.source == SOURCE)
            .order_by(PlayerSourceId.external_id)
        )
    }


def fetch_profiles(
    session: Session,
    *,
    base_url: str,
    cache_root: Path = CACHE_ROOT,
    today: date | None = None,
    refresh: bool = False,
    delay: float = DEFAULT_DELAY,
    transport: httpx.BaseTransport | None = None,  # tests pass a mock, never the live API
    sleep: Callable[[float], None] = time.sleep,
) -> Profiles:
    """One profile per linked player, cached; reads the DB, writes nothing to it."""
    day = today or date.today()
    folder = cache_root / day.isoformat()
    ids = linked_ids(session)
    with httpx.Client(base_url=check_local(base_url), timeout=120, transport=transport) as http:
        f = Fetcher(http, folder, refresh=refresh, delay=delay, sleep=sleep)
        bodies = {tid: f.get(f"/players/{tid}/profile", f"profiles/{tid}.json") for tid in ids}
    write_manifest(folder, base_url)
    return Profiles(day, folder, bodies, {"requests": f.requests, "reused_from_cache": f.reused})


def parse_profile(body: dict) -> dict[str, Any]:
    """The contract fields, or ValueError when a date can't be read."""
    club = body.get("club") or {}
    joined = parse_date(club.get("joined"))
    renewed = parse_date(club.get("lastContractRenewal"))
    dates = [d for d in (joined, renewed) if d]
    return {
        "expires_on": parse_date(club.get("contractExpires")),
        "club_name": club.get("name") or None,
        "joined_on": joined,
        "renewed_on": renewed,
        "signed_on": max(dates) if dates else None,
    }


def parse_position(body: dict) -> dict[str, Any] | None:
    """Main and other positions as Transfermarkt names them, or None."""
    pos = body.get("position") or {}
    main = pos.get("main")
    if not main:
        return None
    others = [o for o in pos.get("other") or [] if o and o != main]
    return {"main_position": main, "other_positions": others}


def load_profiles(session: Session, profiles: Profiles) -> dict[str, Any]:
    manifest = json.loads((profiles.folder / "manifest.json").read_text())
    now = datetime.now(UTC)
    ids = linked_ids(session)
    skipped: Counter = Counter()
    examples: dict[str, list[str]] = {}

    def skip(reason: str, example: str) -> None:
        skipped[reason] += 1
        examples.setdefault(reason, []).append(example)

    rows = []
    positions = []
    no_position = 0
    for tid, body in sorted(profiles.bodies.items()):
        pid = ids.get(tid)
        if pid is None:
            skip("no_longer_linked", tid)
            continue
        if body is None:
            skip("profile_not_found", tid)
            continue
        if body.get("isRetired"):
            skip("retired", tid)
            continue
        position = parse_position(body)
        if position is None:
            no_position += 1
        else:
            positions.append({"player_id": pid, "source": SOURCE, **position})
        try:
            row = parse_profile(body)
        except ValueError as exc:
            skip("unreadable_date", f"{tid}: {exc}")
            continue
        if row["expires_on"] is None:
            # No contract listed (e.g. some loans): the stored row, if any, is kept.
            skip("no_contract_expiry", tid)
            continue
        if row["signed_on"] and row["signed_on"] > profiles.day:
            skip("signed_after_fetch_day", f"{tid}: {row['signed_on']}")
            continue
        rows.append({"player_id": pid, "source": SOURCE, **row})

    snapshot = session.scalar(
        select(SourceSnapshot).where(
            SourceSnapshot.source == SOURCE, SourceSnapshot.version == manifest["version"]
        )
    )
    if snapshot is None:
        snapshot = SourceSnapshot(
            source=SOURCE,
            dataset=LIVE_DATASET,
            version=manifest["version"],
            files=manifest["files"],
            data_through=max((r["signed_on"] for r in rows if r["signed_on"]), default=None),
            retrieved_at=datetime.fromisoformat(manifest["retrieved_at"]),
        )
        session.add(snapshot)
        session.flush()
    for r in (*rows, *positions):
        r.update(snapshot_id=snapshot.id, ingested_at=now)
    written = (
        upsert_changed(
            session,
            PlayerContract,
            rows,
            "uq_player_contracts_player_source",
            ("player_id", "source"),
        )
        if rows
        else 0
    )
    history = [{**r, "captured_on": profiles.day} for r in rows]
    snapshots_written = (
        upsert_changed(
            session,
            PlayerContractSnapshot,
            history,
            "uq_player_contract_snapshots_player_source_day",
            ("player_id", "source", "captured_on"),
        )
        if history
        else 0
    )
    positions_written = (
        upsert_changed(
            session,
            PlayerPosition,
            positions,
            "uq_player_positions_player_source",
            ("player_id", "source"),
        )
        if positions
        else 0
    )
    for reason, items in examples.items():
        log.warning("skipped %s: %d, e.g. %s", reason, len(items), "; ".join(items[:5]))
    return {
        **profiles.stats,
        "linked_players": len(ids),
        "profiles": sum(1 for b in profiles.bodies.values() if b is not None),
        "contracts_seen": len(rows),
        "contracts_written": written,
        "contract_snapshots_written": snapshots_written,
        "with_signing_date": sum(1 for r in rows if r["signed_on"]),
        "positions_seen": len(positions),
        "positions_written": positions_written,
        "profiles_without_position": no_position,
        "skipped": dict(skipped),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--refresh", action="store_true", help="fetch today's responses again")
    parser.add_argument("--delay", type=float, default=DEFAULT_DELAY, help="seconds per request")
    parser.add_argument(
        "--from-cache",
        type=date.fromisoformat,
        metavar="YYYY-MM-DD",
        help="reload that day's cached responses; makes no requests",
    )
    args = parser.parse_args()
    if args.from_cache and args.refresh:
        parser.error("--from-cache and --refresh can't be combined")
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    with SessionLocal() as session:
        profiles = fetch_profiles(
            session,
            base_url=settings.transfermarkt_api_url,
            today=args.from_cache,
            refresh=args.refresh,
            delay=args.delay,
            transport=httpx.MockTransport(refuse) if args.from_cache else None,
        )
    with SessionLocal() as session, session.begin():
        summary = load_profiles(session, profiles)
    log.info("loaded: %s", summary)


if __name__ == "__main__":
    main()
