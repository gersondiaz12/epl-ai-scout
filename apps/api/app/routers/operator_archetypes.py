"""Playstyle archetypes for operators: the active fit (else the newest) with
its archetypes, and renaming an archetype lineage. Operators only
(router-level dependency: 401 without a token, 403 for a scout). A name is
for display only: it never changes a score or the engine's CONFIG_VERSION."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Operator, require_operator
from app.db import get_session
from app.models import StyleArchetype, StyleArchetypeFit, StyleArchetypeName
from app.schemas import (
    ArchetypeFitOut,
    ArchetypeNameIn,
    ArchetypeNameOut,
    ArchetypeOut,
    ArchetypesOut,
)
from app.similarity.archetype_store import active_fit, archetypes

router = APIRouter(prefix="/operator", tags=["operator"], dependencies=[Depends(require_operator)])

SessionDep = Annotated[Session, Depends(get_session)]
LineageId = Annotated[int, Path(gt=0)]


def _names(session: Session, lineage_ids: set[int]) -> dict[int, list[StyleArchetypeName]]:
    out: dict[int, list[StyleArchetypeName]] = {}
    if lineage_ids:
        for n in session.scalars(
            select(StyleArchetypeName)
            .where(StyleArchetypeName.lineage_id.in_(lineage_ids))
            .order_by(StyleArchetypeName.id.desc())
        ):
            out.setdefault(n.lineage_id, []).append(n)
    return out


@router.get("/archetypes", response_model=ArchetypesOut)
def list_archetypes(session: SessionDep) -> ArchetypesOut:
    fit = active_fit(session) or session.scalar(
        select(StyleArchetypeFit).order_by(StyleArchetypeFit.id.desc()).limit(1)
    )
    if fit is None:
        return ArchetypesOut(fit=None, archetypes=[])
    rows = archetypes(session, fit.id)
    names = _names(session, {a.lineage_id for a in rows})
    return ArchetypesOut(
        fit=ArchetypeFitOut(
            id=fit.id,
            fitted_at=fit.fitted_at,
            vector_version_id=fit.vector_version_id,
            passed=fit.passed,
            is_active=fit.is_active,
            metrics=fit.metrics,
        ),
        archetypes=[
            ArchetypeOut(
                lineage_id=a.lineage_id,
                position=a.position.value,
                ordinal=a.ordinal,
                name=names[a.lineage_id][0].name if a.lineage_id in names else a.default_name,
                default_name=a.default_name,
                size=a.size,
                in_use=a.in_use,
                centroid_z=a.centroid_z,
                centroid_per90=a.centroid_per90,
                distinctive=a.distinctive,
                names=[
                    ArchetypeNameOut(
                        name=n.name,
                        reason=n.reason,
                        decided_by=n.decided_by,
                        decided_at=n.decided_at,
                    )  # fmt: skip
                    for n in names.get(a.lineage_id, [])
                ],
            )
            for a in rows
        ],
    )


@router.post("/archetypes/{lineage_id}/names", response_model=ArchetypeNameOut)
def rename_archetype(
    lineage_id: LineageId, body: ArchetypeNameIn, user: Operator, session: SessionDep
) -> ArchetypeNameOut:
    name, reason = body.name.strip(), body.reason.strip()
    if not name or not reason:
        raise HTTPException(422, "A name and a reason are required.")
    exists = session.scalar(
        select(StyleArchetype.id).where(StyleArchetype.lineage_id == lineage_id).limit(1)
    )
    if exists is None:
        raise HTTPException(404, "No such archetype.")
    row = StyleArchetypeName(
        lineage_id=lineage_id, name=name, reason=reason, decided_by=f"operator:{user.sub}"
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return ArchetypeNameOut(
        name=row.name, reason=row.reason, decided_by=row.decided_by, decided_at=row.decided_at
    )
