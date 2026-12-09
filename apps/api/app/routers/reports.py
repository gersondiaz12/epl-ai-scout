"""Scouting reports for signed-in users (scouts and operators).

POST /reports returns the validated report for this player, need and data
version, or generates one; GET /reports/lookup only reads, never calls Claude.
GET /reports/mine, /reports/mine/saved and /reports/{id} read only the caller's own
generations and reports. A report is returned only after every number in it passed the grounding
validator (app.reports.validate); otherwise the answer is "unavailable".
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.config import settings
from app.db import get_session
from app.reports import service
from app.reports.claude import ReportWriter, get_report_writer
from app.reports.schemas import (
    ReportHistory,
    ReportOut,
    ReportRequest,
    SavedReports,
    StoredReportOut,
)

router = APIRouter(prefix="/reports", tags=["reports"])

SessionDep = Annotated[Session, Depends(get_session)]
WriterDep = Annotated[ReportWriter | None, Depends(get_report_writer)]


@router.post("")
def create_report(
    body: ReportRequest, user: CurrentUser, session: SessionDep, writer: WriterDep
) -> ReportOut:
    s = service.subject(session, body.club_slug, body.slot, body.player_id)
    return service.generate(session, user, writer, s)


@router.get("/lookup")
def lookup_report(
    user: CurrentUser,
    session: SessionDep,
    writer: WriterDep,
    player_id: Annotated[int, Query(gt=0)],
    club_slug: Annotated[str, Query(min_length=1, max_length=64)],
    slot: Annotated[str, Query(min_length=2, max_length=2)],
) -> ReportOut:
    s = service.subject(session, club_slug, slot, player_id)
    return service.lookup(session, writer.model if writer else settings.report_model, s)


@router.get("/mine")
def my_reports(user: CurrentUser, session: SessionDep) -> ReportHistory:
    return service.history(session, user.sub)


@router.get("/mine/saved")
def my_saved_reports(user: CurrentUser, session: SessionDep) -> SavedReports:
    """The newest checked report per player and need among the caller's own."""
    return service.saved(session, user.sub)


@router.get("/{report_id}")
def my_report(
    user: CurrentUser, session: SessionDep, report_id: Annotated[int, Path(gt=0)]
) -> StoredReportOut:
    return service.own_report(session, user.sub, report_id)
