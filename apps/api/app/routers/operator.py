"""Operator-only routes. Every route here requires the operator role (the
router-level dependency), checked against the verified JWT: 401 without a
valid token, 403 for a scout."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from app.auth import require_operator
from app.db import get_session
from app.models import Season, SourceSnapshot, StyleVectorVersion, ValuationModel
from app.schemas import (
    OperatorStatusOut,
    SnapshotStatusOut,
    StyleBuildStatusOut,
    ValuationModelStatusOut,
)

router = APIRouter(prefix="/operator", tags=["operator"], dependencies=[Depends(require_operator)])


@router.get("/status")
def status(session: Annotated[Session, Depends(get_session)]) -> OperatorStatusOut:
    season = session.scalar(select(Season.label).where(Season.is_current))
    snapshots = session.scalars(
        select(SourceSnapshot)
        .ext(distinct_on(SourceSnapshot.source, SourceSnapshot.dataset))
        .order_by(SourceSnapshot.source, SourceSnapshot.dataset, SourceSnapshot.retrieved_at.desc())
    ).all()
    models = session.scalars(
        select(ValuationModel).where(ValuationModel.is_active).order_by(ValuationModel.variant)
    ).all()
    build = session.scalar(select(StyleVectorVersion).where(StyleVectorVersion.is_current))
    return OperatorStatusOut(
        current_season=season,
        snapshots=[
            SnapshotStatusOut(
                source=s.source,
                dataset=s.dataset,
                version=s.version,
                data_through=s.data_through,
                retrieved_at=s.retrieved_at,
            )
            for s in snapshots
        ],
        valuation_models=[
            ValuationModelStatusOut(version=m.version, variant=m.variant, trained_at=m.trained_at)
            for m in models
        ],
        style_build=None
        if build is None
        else StyleBuildStatusOut(
            id=build.id, built_at=build.built_at, window_seasons=build.window_seasons
        ),
    )
