"""Reading archetypes from the database: the active fit, its archetypes in
use, and each lineage's current name (the newest operator name, else the
deterministic default)."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import StyleArchetype, StyleArchetypeFit, StyleArchetypeName


def active_fit(session: Session) -> StyleArchetypeFit | None:
    return session.scalar(select(StyleArchetypeFit).where(StyleArchetypeFit.is_active))


def archetypes(session: Session, fit_id: int) -> list[StyleArchetype]:
    return list(
        session.scalars(
            select(StyleArchetype)
            .where(StyleArchetype.fit_id == fit_id)
            .order_by(StyleArchetype.position, StyleArchetype.ordinal)
        )
    )


def latest_names(session: Session, lineage_ids: set[int]) -> dict[int, StyleArchetypeName]:
    """The newest operator name per lineage (append-only; the newest wins)."""
    out: dict[int, StyleArchetypeName] = {}
    if not lineage_ids:
        return out
    for n in session.scalars(
        select(StyleArchetypeName)
        .where(StyleArchetypeName.lineage_id.in_(lineage_ids))
        .order_by(StyleArchetypeName.id)
    ):
        out[n.lineage_id] = n
    return out


def display_names(session: Session, rows: list[StyleArchetype]) -> dict[int, str]:
    """Lineage id -> the name to show."""
    named = latest_names(session, {a.lineage_id for a in rows})
    return {
        a.lineage_id: named[a.lineage_id].name if a.lineage_id in named else a.default_name
        for a in rows
    }


@dataclass(frozen=True)
class Assigned:
    """A player's archetype: the nearest in-use centroid in their group."""

    lineage_id: int
    name: str  # the newest operator name, else the deterministic default
    group: str
    distance: float  # from the player's vector to the centroid, z units, 4 places
    of: int  # archetypes in use in the group


@dataclass(frozen=True)
class Assignments:
    fit_id: int | None = None  # None: no active fit
    groups: frozenset[str] = frozenset()  # groups whose fit passed
    players: dict[int, Assigned] = field(default_factory=dict)


def assign(session: Session, vectors: Iterable[tuple[int, str, Iterable[float]]]) -> Assignments:
    """Assign (player id, group, embedding) vectors to the active fit's nearest
    in-use archetype in their group; ties go to the lower ordinal. Players in a
    group that failed the fit get none. The one assignment used everywhere:
    the engine (app.engines.inputs.read_archetypes) and the API both call it."""
    from app.similarity.archetypes import nearest
    from app.similarity.vectors import METRICS

    fit = active_fit(session)
    if fit is None:
        return Assignments()
    rows = [x for x in archetypes(session, fit.id) if x.in_use]
    names = display_names(session, rows)
    by_group: dict[str, list[StyleArchetype]] = defaultdict(list)
    for x in sorted(rows, key=lambda x: x.ordinal):
        by_group[x.position.value].append(x)
    players: dict[int, Assigned] = {}
    for pid, group_key, embedding in sorted(vectors, key=lambda v: v[0]):
        group = by_group.get(group_key)
        if not group:
            continue
        i, d = nearest(list(embedding), [[x.centroid_z[m] for m in METRICS] for x in group])
        players[pid] = Assigned(
            group[i].lineage_id, names[group[i].lineage_id], group_key, round(d, 4), len(group)
        )
    return Assignments(fit.id, frozenset(by_group), players)
