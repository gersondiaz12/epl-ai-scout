"""Everything the engines read, in one pass, as plain data. The engines are
pure functions of a League, so tests can build one by hand."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engines.config import POSITION_SLOT
from app.models import (
    Club,
    Player,
    PlayerContract,
    PlayerPosition,
    PlayerSeasonStats,
    Season,
    SourceSnapshot,
)

# Per-90 inputs summed from current-season rows. A null in any row makes the
# total unknown (None), never 0.
TOTALS = ("goals", "assists", "xg", "xa", "saves", "xg_conceded", "tackles", "cbi", "recoveries")


@dataclass(frozen=True)
class PlayerIn:
    player_id: int
    name: str
    club_id: int  # current club
    group: str  # FPL position group: GK/DEF/MID/FWD
    birth_date: date | None
    main_slot: str | None  # None: no Transfermarkt position
    other_slots: tuple[str, ...]
    season_minutes: int  # league minutes this season, all clubs
    minutes_at_club: int  # league minutes this season at the current club
    totals: dict[str, float | None]  # season totals, all clubs
    contract_expires: date | None


@dataclass
class League:
    season: str
    clubs: dict[int, tuple[str, str]]  # id -> (slug, name)
    players: list[PlayerIn] = field(default_factory=list)
    positions_captured_on: date | None = None
    contracts_captured_on: date | None = None


def slots_of(main: str | None, others: list[str]) -> tuple[str | None, tuple[str, ...]]:
    main_slot = POSITION_SLOT.get(main) if main else None
    other = sorted({POSITION_SLOT[o] for o in others if o in POSITION_SLOT} - {main_slot})
    return main_slot, tuple(other)


def read_league(session: Session) -> League:
    season = session.scalar(select(Season).where(Season.is_current))
    if season is None:
        raise RuntimeError("no current season")
    rows: dict[int, list[PlayerSeasonStats]] = defaultdict(list)
    for r in session.scalars(
        select(PlayerSeasonStats).where(PlayerSeasonStats.season_id == season.id)
    ):
        rows[r.player_id].append(r)
    players = {p.id: p for p in session.scalars(select(Player).where(Player.id.in_(rows)))}
    positions = {
        p.player_id: p
        for p in session.scalars(
            select(PlayerPosition).where(PlayerPosition.source == "transfermarkt")
        )
    }
    contracts = {
        c.player_id: c
        for c in session.scalars(
            select(PlayerContract).where(PlayerContract.source == "transfermarkt")
        )
    }

    def captured(ids: list[int]) -> date | None:
        if not ids:
            return None
        retrieved = session.scalars(
            select(SourceSnapshot.retrieved_at).where(SourceSnapshot.id.in_(ids))
        ).all()
        return max(retrieved).date() if retrieved else None

    league = League(
        season=season.label,
        clubs={c.id: (c.slug, c.name) for c in session.scalars(select(Club))},
        positions_captured_on=captured(sorted({p.snapshot_id for p in positions.values()})),
        contracts_captured_on=captured(sorted({c.snapshot_id for c in contracts.values()})),
    )
    for pid, player_rows in sorted(rows.items()):
        now = next((r for r in player_rows if r.is_current_club), player_rows[0])
        pos = positions.get(pid)
        main, others = slots_of(
            pos.main_position if pos else None, pos.other_positions if pos else []
        )
        totals: dict[str, float | None] = {}
        for t in TOTALS:
            values = [getattr(r, t) for r in player_rows]
            totals[t] = None if any(v is None for v in values) else float(sum(values))
        contract = contracts.get(pid)
        league.players.append(
            PlayerIn(
                player_id=pid,
                name=players[pid].name,
                club_id=now.club_id,
                group=now.position.value,
                birth_date=players[pid].birth_date,
                main_slot=main,
                other_slots=others,
                season_minutes=sum(r.minutes for r in player_rows),
                minutes_at_club=sum(r.minutes for r in player_rows if r.club_id == now.club_id),
                totals=totals,
                contract_expires=contract.expires_on if contract else None,
            )
        )
    return league
