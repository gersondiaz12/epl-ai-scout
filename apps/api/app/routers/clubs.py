from dataclasses import asdict
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.engines.config import SLOTS
from app.engines.inputs import League, read_league
from app.engines.needs import club_needs
from app.engines.targets import club_targets
from app.metrics import PER90_MIN_MINUTES, per90_values
from app.models import Club, ClubSeason
from app.queries import age_on, get_season, row_totals, season_rows
from app.schemas import (
    ClubNeedsOut,
    ClubOut,
    ClubSummaryOut,
    ClubTargetsOut,
    Per90,
    PlayerArchetypeOut,
    SquadPlayerOut,
    TargetArchetypesOut,
    TopScorer,
)
from app.similarity.archetype_store import assign

router = APIRouter(prefix="/clubs", tags=["clubs"])
AsOfQuery = Annotated[
    date | None, Query(description="Date for ages and contract expiry. Default: today.")
]

SessionDep = Annotated[Session, Depends(get_session)]
SeasonQuery = Annotated[
    str | None, Query(description="Season label, e.g. 2026-27. Default: current.")
]


@router.get("")
def list_clubs(session: SessionDep, season: SeasonQuery = None) -> list[ClubSummaryOut]:
    """Clubs in the season's league, with squad figures computed from player rows."""
    s = get_season(session, season)
    today = date.today()
    memberships = session.scalars(
        select(ClubSeason)
        .where(ClubSeason.season_id == s.id)
        .join(ClubSeason.club)
        .order_by(Club.name)
    ).all()
    rows = season_rows(session, s.id)

    out = []
    for m in memberships:
        club_rows = [r for r in rows if r.club_id == m.club_id]
        current = [r for r in club_rows if r.is_current_club]
        ages = [a for r in current if (a := age_on(r.player.birth_date, today)) is not None]
        top = max(club_rows, key=lambda r: (r.goals, r.assists), default=None)
        out.append(
            ClubSummaryOut(
                slug=m.club.slug,
                name=m.club.name,
                short_name=m.club.short_name,
                ground=m.club.ground,
                city=m.club.city,
                promoted=m.promoted,
                squad_size=len(current),
                average_age=sum(ages) / len(ages) if ages else None,
                top_scorer=TopScorer(player_id=top.player_id, name=top.player.name, goals=top.goals)
                if top and top.goals > 0
                else None,
            )
        )
    return out


@router.get("/{slug}")
def get_club(slug: str, session: SessionDep, season: SeasonQuery = None) -> ClubOut:
    """A club and every player with league minutes for it this season (or in its squad now)."""
    s = get_season(session, season)
    membership = session.scalar(
        select(ClubSeason)
        .join(ClubSeason.club)
        .where(Club.slug == slug, ClubSeason.season_id == s.id)
    )
    if membership is None:
        raise HTTPException(404, f"Club {slug!r} not found in {s.label}")
    today = date.today()
    rows = [r for r in season_rows(session, s.id) if r.club_id == membership.club_id]
    club = membership.club
    return ClubOut(
        slug=club.slug,
        name=club.name,
        short_name=club.short_name,
        ground=club.ground,
        city=club.city,
        promoted=membership.promoted,
        season=s.label,
        per90_min_minutes=PER90_MIN_MINUTES,
        squad=[
            SquadPlayerOut(
                player_id=r.player_id,
                name=r.player.name,
                position=r.position,
                age=age_on(r.player.birth_date, today),
                is_current_club=r.is_current_club,
                appearances=r.appearances,
                minutes=r.minutes,
                goals=r.goals,
                assists=r.assists,
                per90=Per90(**per90_values(row_totals(r))),
            )
            for r in sorted(rows, key=lambda r: (-r.minutes, r.player.name))
        ],
    )


@router.get("/{slug}/needs")
def get_club_needs(
    slug: str,
    session: SessionDep,
    as_of: AsOfQuery = None,
) -> ClubNeedsOut:
    """The club's 10 position slots, most needed first, each with its score,
    severity, findings and every component's raw numbers (app.engines.needs)."""
    return ClubNeedsOut(
        **club_needs(read_league(session), current_club(session, slug).id, as_of or date.today())
    )


@router.get("/{slug}/needs/{slot}/targets")
def get_club_targets(
    slug: str,
    slot: str,
    session: SessionDep,
    as_of: AsOfQuery = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ClubTargetsOut:
    """League players ranked for one of the club's needs, best first, each with
    every component's score, weight and raw numbers (app.engines.targets).
    The club's own players are never candidates."""
    if slot not in SLOTS:
        raise HTTPException(422, f"slot must be one of {', '.join(SLOTS)}")
    club = current_club(session, slug)
    league = read_league(session)
    out = club_targets(league, club.id, slot, as_of or date.today(), limit)
    return ClubTargetsOut(
        **out,
        archetypes=target_archetypes(session, league, [c["player_id"] for c in out["candidates"]]),
    )


def target_archetypes(session: Session, league: League, ids: list[int]) -> TargetArchetypesOut:
    """The candidates' archetypes, from the same assignment the engine uses
    (app.similarity.archetype_store.assign); outside the engine, so the
    ranking never depends on it."""
    found = assign(
        session,
        ((p, league.style[p].group, league.style[p].embedding) for p in ids if p in league.style),
    )
    if found.fit_id is None:
        return TargetArchetypesOut(fit_id=None, players={}, missing={})
    players, missing = {}, {}
    for p in ids:
        if p in found.players:
            a = found.players[p]
            players[p] = PlayerArchetypeOut(fit_id=found.fit_id, **asdict(a))
        else:
            missing[p] = "no_style_vector" if p not in league.style else "no_archetypes"
    return TargetArchetypesOut(fit_id=found.fit_id, players=players, missing=missing)


def current_club(session: Session, slug: str) -> Club:
    s = get_season(session, None)
    club = session.scalar(
        select(Club)
        .join(ClubSeason, ClubSeason.club_id == Club.id)
        .where(Club.slug == slug, ClubSeason.season_id == s.id)
    )
    if club is None:
        raise HTTPException(404, f"Club {slug!r} not found in {s.label}")
    return club
