"""Operator review queue for unmatched records. Operators only (router-level
dependency: 401 without a token, 403 for a scout). Decisions go through
app.identity.review, which writes append-only manual overrides via
app.identity.resolve.decide; the matcher never overwrites them."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import Operator, require_operator
from app.db import get_session
from app.identity import review
from app.models import PlayerMatchDecision, UnmatchedRecord
from app.schemas import (
    CandidateOut,
    LinkIn,
    MatchDecisionOut,
    MatchDecisionsOut,
    ReasonIn,
    SourceQueueOut,
    UnmatchedQueueOut,
    UnmatchedRecordOut,
)

router = APIRouter(prefix="/operator", tags=["operator"], dependencies=[Depends(require_operator)])

SessionDep = Annotated[Session, Depends(get_session)]
SourceQ = Annotated[str | None, Query(min_length=1, max_length=32, pattern=r"^[a-z_]+$")]
RecordId = Annotated[int, Path(gt=0)]


def _decision(
    d: PlayerMatchDecision, names: dict[int, str], withdrawn: dict[int, int] | None = None
) -> MatchDecisionOut:
    # undo() stores a note superseded by itself; the decision it withdrew points at it.
    is_note = d.superseded_by == d.id
    return MatchDecisionOut(
        id=d.id,
        source=d.source,
        decision=d.decision,
        external_id=d.external_id,
        player_id=d.player_id,
        player_name=names.get(d.player_id) if d.player_id else None,
        reason=d.reason,
        decided_by=d.decided_by,
        decided_at=d.decided_at,
        active=d.superseded_by is None,
        withdrawal=is_note,
        withdraws=(withdrawn or {}).get(d.id) if is_note else None,
    )


def _candidate(c: dict, side: str) -> CandidateOut:
    key = str(c.get("key"))
    return CandidateOut(
        key=key,
        player_id=int(key) if side == "source_record" and key.isdigit() else None,
        name=c.get("name"),
        birth_date=c.get("birth_date"),
        club=c.get("club"),
        score=c.get("score"),
        stage=c.get("stage"),
        failed_on=c.get("failed_on"),
        claimed_by=[str(k) for k in c["claimed_by"]] if c.get("claimed_by") else None,
    )


def _records(session: Session, rows: list[UnmatchedRecord]) -> list[UnmatchedRecordOut]:
    times = review.run_times(session, rows)
    decisions = review.decisions_for(session, rows)
    names = review.player_names(session, {d.player_id for ds in decisions.values() for d in ds})
    return [
        UnmatchedRecordOut(
            id=r.id,
            source=r.source,
            dataset=r.dataset,
            side=r.side,
            external_id=r.external_id,
            player_id=r.player_id,
            name=r.name,
            birth_date=r.birth_date,
            club_name=r.club_name,
            reason=r.reason,
            candidates=[_candidate(c, r.side) for c in r.candidates if c.get("key") is not None],
            first_seen_at=times.get(r.first_seen_run_id),
            last_seen_at=times.get(r.last_seen_run_id),
            decisions=[_decision(d, names) for d in decisions[r.id]],
        )
        for r in rows
    ]


@router.get("/unmatched")
def unmatched(
    session: SessionDep,
    source: SourceQ = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> UnmatchedQueueOut:
    """Open unmatched records, newest first, optionally for one source."""
    counts = review.sources(session)
    if source is not None and source not in {s for s, _ in counts}:
        raise HTTPException(404, "Unknown source.")
    rows, total = review.queue(session, source, limit)
    return UnmatchedQueueOut(
        sources=[SourceQueueOut(source=s, open=n) for s, n in counts],
        source=source,
        items=_records(session, rows),
        total=total,
        limit=limit,
    )


@router.get("/match-decisions")
def match_decisions(
    session: SessionDep,
    source: SourceQ = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> MatchDecisionsOut:
    """Who decided what and when, newest first (superseded ones included)."""
    rows = review.recent_decisions(session, source, limit)
    names = review.player_names(session, {d.player_id for d in rows})
    withdrawn = review.withdrawn_by(session, [d.id for d in rows if d.superseded_by == d.id])
    return MatchDecisionsOut(items=[_decision(d, names, withdrawn) for d in rows])


def _resolve(session: Session, user, record_id: int, action: str, reason: str, key=None):
    try:
        made = review.resolve(
            session,
            record_id=record_id,
            action=action,
            reason=reason,
            by=f"operator:{user.sub}",
            candidate_key=key,
        )
        session.commit()
    except review.ReviewError as e:
        session.rollback()
        raise HTTPException(e.status, str(e)) from None
    except IntegrityError:  # another decision landed at the same moment
        session.rollback()
        raise HTTPException(409, "Another decision was just made for this record.") from None
    names = review.player_names(session, {d.player_id for d in made})
    return MatchDecisionsOut(items=[_decision(d, names) for d in made])


@router.post("/unmatched/{record_id}/link")
def link(
    record_id: RecordId, body: LinkIn, user: Operator, session: SessionDep
) -> MatchDecisionsOut:
    """Confirm the match with one of the record's candidates."""
    return _resolve(session, user, record_id, "link", body.reason, body.candidate_key)


@router.post("/unmatched/{record_id}/reject-candidates")
def reject_candidates(
    record_id: RecordId, body: ReasonIn, user: Operator, session: SessionDep
) -> MatchDecisionsOut:
    """Never link this record to any of its current candidates."""
    return _resolve(session, user, record_id, "reject_candidates", body.reason)


@router.post("/unmatched/{record_id}/out-of-scope")
def out_of_scope(
    record_id: RecordId, body: ReasonIn, user: Operator, session: SessionDep
) -> MatchDecisionsOut:
    """The record has no counterpart (e.g. not a Premier League player); stop queueing it."""
    return _resolve(session, user, record_id, "out_of_scope", body.reason)
