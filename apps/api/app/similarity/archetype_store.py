"""Reading archetypes from the database: the active fit, its archetypes in
use, and each lineage's current name (the newest operator name, else the
deterministic default)."""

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
