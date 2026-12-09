"""Everything the engines read, in one pass, as plain data. The engines are
pure functions of a League, so tests can build one by hand."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engines import config
from app.engines.config import POSITION_SLOT, VALUATION_VARIANT
from app.models import (
    Club,
    Player,
    PlayerContract,
    PlayerPosition,
    PlayerSeasonStats,
    PlayerStyleVector,
    Position,
    Season,
    SourceSnapshot,
    StyleVectorVersion,
    ValuationModel,
    ValuationPrediction,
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


@dataclass(frozen=True)
class StyleIn:
    """A player's vector in the current style build (app.similarity)."""

    group: str  # the FPL group it was normalised in
    embedding: tuple[float, ...]


@dataclass(frozen=True)
class ArchetypeIn:
    """A player's archetype in the active fit: the nearest centroid in their
    group to their current style vector (app.similarity.archetypes.nearest)."""

    lineage_id: int
    name: str  # the newest operator name, else the deterministic default
    group: str
    distance: float  # from the player's vector to the centroid, z units


@dataclass(frozen=True)
class ValueIn:
    """The active valuation model's stored prediction with its bargain signal."""

    model_version: str
    predicted_value_eur: int
    current_value_eur: int
    current_valued_on: date
    bargain_log: float


@dataclass
class League:
    season: str
    clubs: dict[int, tuple[str, str]]  # id -> (slug, name)
    players: list[PlayerIn] = field(default_factory=list)
    positions_captured_on: date | None = None
    contracts_captured_on: date | None = None
    # League match minutes each club has played this season: its goalkeepers'
    # minutes, since exactly one is always on the pitch.
    club_match_minutes: dict[int, int] = field(default_factory=dict)
    style_build_id: int | None = None
    style: dict[int, StyleIn] = field(default_factory=dict)
    # Playstyle archetypes, read only when config.TACTICAL_FIT_ENABLED.
    archetype_fit_id: int | None = None
    archetype_groups: frozenset[str] = frozenset()  # groups whose fit passed
    archetypes: dict[int, ArchetypeIn] = field(default_factory=dict)
    valuations: dict[int, ValueIn] = field(default_factory=dict)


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
    for r in (r for player_rows in rows.values() for r in player_rows):
        if r.position == Position.GK:
            league.club_match_minutes[r.club_id] = (
                league.club_match_minutes.get(r.club_id, 0) + r.minutes
            )
    build = session.scalar(select(StyleVectorVersion).where(StyleVectorVersion.is_current))
    if build is not None:
        league.style_build_id = build.id
        for v in session.scalars(
            select(PlayerStyleVector).where(PlayerStyleVector.version_id == build.id)
        ):
            league.style[v.player_id] = StyleIn(
                v.position.value, tuple(float(x) for x in v.embedding)
            )
    if config.TACTICAL_FIT_ENABLED:
        read_archetypes(session, league)
    model = session.scalar(
        select(ValuationModel).where(
            ValuationModel.is_active, ValuationModel.variant == VALUATION_VARIANT
        )
    )
    if model is not None:
        for pred in session.scalars(
            select(ValuationPrediction).where(
                ValuationPrediction.model_id == model.id,
                ValuationPrediction.bargain_log.is_not(None),
            )
        ):
            league.valuations[pred.player_id] = ValueIn(
                model.version,
                pred.predicted_value_eur,
                pred.current_value_eur,
                pred.current_valued_on,
                pred.bargain_log,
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


def read_archetypes(session: Session, league: League) -> None:
    """Assign every player with a style vector to the active fit's nearest
    archetype in their group (groups that failed the fit get none)."""
    from app.similarity.archetype_store import active_fit, archetypes, display_names
    from app.similarity.archetypes import nearest
    from app.similarity.vectors import METRICS

    fit = active_fit(session)
    if fit is None:
        return
    rows = [x for x in archetypes(session, fit.id) if x.in_use]
    names = display_names(session, rows)
    by_group: dict[str, list] = defaultdict(list)
    for x in sorted(rows, key=lambda x: x.ordinal):
        by_group[x.position.value].append(x)
    league.archetype_fit_id = fit.id
    league.archetype_groups = frozenset(by_group)
    for pid, v in sorted(league.style.items()):
        group = by_group.get(v.group)
        if not group:
            continue
        i, d = nearest(list(v.embedding), [[x.centroid_z[m] for m in METRICS] for x in group])
        league.archetypes[pid] = ArchetypeIn(
            group[i].lineage_id, names[group[i].lineage_id], v.group, round(d, 4)
        )
