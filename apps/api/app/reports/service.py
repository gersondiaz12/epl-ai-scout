"""Report generation: trusted inputs, the cache, limits, attempts and the retry.

1. The input comes only from the server: the club and need from the database,
   today's ranking from app.engines.targets, and that player's row of it
   (app.reports.facts). Nothing about the player comes from the request.
2. The report key is (player, club, slot, facts_hash, model, prompt version,
   schema version). A stored draft for the key is returned without a call.
3. Otherwise, under a per-user and a per-key advisory lock: check the rate
   limits, call Claude, store the attempt, and retry once (naming what went
   wrong) unless the API itself failed.

No grounding validator exists yet, so a draft that matches the schema is
stored as "unvalidated" and returned with validated=False. Nothing here ever
writes scouting_reports (validated reports only) or marks anything passed.
"""

import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, timedelta

from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.auth import Principal
from app.config import settings
from app.engines.config import SLOTS
from app.engines.inputs import read_league
from app.engines.targets import club_targets
from app.models import ReportAttempt
from app.reports.claude import PROMPT_VERSION, ReportWriter, WriterResult
from app.reports.facts import build_facts, facts_hash
from app.reports.schemas import SCHEMA_VERSION, ReportDraft, ReportOut
from app.routers.clubs import current_club

log = logging.getLogger(__name__)

USER_LOCK, KEY_LOCK = 7101, 7102  # advisory lock namespaces


@dataclass(frozen=True)
class Subject:
    """One player for one need, with the facts built for them today."""

    player_id: int
    club_id: int
    slot: str
    as_of: date
    config_version: str
    facts: dict
    facts_hash: str

    def key(self, model: str) -> tuple:
        return (
            self.player_id,
            self.club_id,
            self.slot,
            self.facts_hash,
            model,
            PROMPT_VERSION,
            SCHEMA_VERSION,
        )


def subject(session: Session, club_slug: str, slot: str, player_id: int) -> Subject:
    if slot not in SLOTS:
        raise HTTPException(422, f"slot must be one of {', '.join(SLOTS)}")
    club = current_club(session, club_slug)  # 404 if not a club this season
    as_of = date.today()
    targets = club_targets(read_league(session), club.id, slot, as_of)  # every candidate
    facts = build_facts(targets, player_id)
    if facts is None:
        raise HTTPException(404, "That player isn't ranked for this need.")
    return Subject(
        player_id, club.id, slot, as_of, targets["config_version"], facts, facts_hash(facts)
    )


# ---------- Cache ----------


def cached(session: Session, s: Subject, model: str) -> ReportAttempt | None:
    """The stored unvalidated draft for this key, if any."""
    player_id, club_id, slot, fhash, model, prompt, schema = s.key(model)
    return session.scalar(
        select(ReportAttempt).where(
            ReportAttempt.validation_status == "unvalidated",
            ReportAttempt.player_id == player_id,
            ReportAttempt.club_id == club_id,
            ReportAttempt.slot == slot,
            ReportAttempt.facts_hash == fhash,
            ReportAttempt.model_requested == model,
            ReportAttempt.prompt_version == prompt,
            ReportAttempt.schema_version == schema,
        )
    )


def from_attempt(a: ReportAttempt, *, cached: bool, facts: dict) -> ReportOut:
    return ReportOut(
        status="unvalidated",
        validated=False,
        cached=cached,
        report=ReportDraft.model_validate(a.draft),
        facts=facts,
        facts_hash=a.facts_hash,
        attempt_id=a.id,
        model_requested=a.model_requested,
        model_served=a.model_served,
        prompt_version=a.prompt_version,
        schema_version=a.schema_version,
        config_version=a.config_version,
        as_of=a.as_of,
        generated_at=a.created_at,
    )


def unavailable(reason: str, s: Subject | None = None) -> ReportOut:
    return ReportOut(
        status="unavailable",
        validated=False,
        reason=reason,
        facts_hash=s.facts_hash if s else None,
        prompt_version=PROMPT_VERSION,
        schema_version=SCHEMA_VERSION,
    )


# ---------- Locks and limits ----------


@contextmanager
def advisory_locks(session: Session, *keys: tuple[int, str]) -> Iterator[None]:
    """Session-level Postgres advisory locks on their own connection, held while
    the Claude call runs (so the main session can commit attempts freely).
    Always taken in the order given: user, then report key."""
    conn = session.get_bind().connect().execution_options(isolation_level="AUTOCOMMIT")
    try:
        for space, key in keys:
            conn.execute(text("SELECT pg_advisory_lock(:s, hashtext(:k))"), {"s": space, "k": key})
        yield
    finally:
        for space, key in reversed(keys):
            conn.execute(
                text("SELECT pg_advisory_unlock(:s, hashtext(:k))"), {"s": space, "k": key}
            )
        conn.close()


def check_limits(session: Session, user_sub: str) -> None:
    """429 if this user (or everyone) has used up a window. Counts generations
    (attempts sharing a generation_id), so a retry doesn't cost the user twice."""
    now = session.scalar(select(func.now()))
    windows = (
        (timedelta(hours=1), settings.report_limit_per_hour, ReportAttempt.user_sub == user_sub),
        (timedelta(days=1), settings.report_limit_per_day, ReportAttempt.user_sub == user_sub),
        (timedelta(days=1), settings.report_limit_global_per_day, True),
    )
    for window, limit, who in windows:
        used, oldest = session.execute(
            select(
                func.count(func.distinct(ReportAttempt.generation_id)),
                func.min(ReportAttempt.created_at),
            ).where(who, ReportAttempt.created_at > now - window)
        ).one()
        if used >= limit:
            start = oldest if oldest is not None else now  # a limit of 0
            wait = max(1, int((start + window - now).total_seconds()) + 1)
            raise HTTPException(
                429,
                "Report limit reached. Try again later.",
                headers={"Retry-After": str(wait)},
            )


# ---------- Generation ----------


def record(
    session: Session,
    s: Subject,
    user: Principal,
    writer: ReportWriter,
    generation_id: str,
    number: int,
    result: WriterResult,
) -> ReportAttempt:
    drafted = result.outcome == "drafted"
    attempt = ReportAttempt(
        generation_id=generation_id,
        attempt_number=number,
        user_sub=user.sub,
        user_role=user.role,
        player_id=s.player_id,
        club_id=s.club_id,
        slot=s.slot,
        facts_hash=s.facts_hash,
        config_version=s.config_version,
        as_of=s.as_of,
        prompt_version=PROMPT_VERSION,
        schema_version=SCHEMA_VERSION,
        model_requested=writer.model,
        model_served=result.model_served if result.outcome != "api_error" else None,
        # No validator yet: a schema-valid draft is never "passed".
        validation_status="unvalidated" if drafted else result.outcome,
        draft=result.draft.model_dump() if drafted and result.draft else None,
        error_detail=None if drafted else (result.detail or result.outcome)[:500],
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
    )
    session.add(attempt)
    session.commit()
    log.info(
        "report attempt %s/%s for player %s %s: %s",
        generation_id,
        number,
        s.player_id,
        s.slot,
        attempt.validation_status,
    )
    return attempt


FAILURE_NOTES = {
    "refused": "it was declined.",
    "truncated": "it was cut off before it finished; keep it short.",
    "unparseable": "it didn't match the required output format.",
}


def generate(
    session: Session, user: Principal, writer: ReportWriter | None, s: Subject
) -> ReportOut:
    if writer is None:
        return unavailable("not_configured", s)
    hit = cached(session, s, writer.model)
    if hit is not None:
        return from_attempt(hit, cached=True, facts=s.facts)

    key = "|".join(map(str, s.key(writer.model)))
    with advisory_locks(session, (USER_LOCK, user.sub), (KEY_LOCK, key)):
        session.expire_all()
        hit = cached(session, s, writer.model)  # written while we waited
        if hit is not None:
            return from_attempt(hit, cached=True, facts=s.facts)
        check_limits(session, user.sub)

        generation_id = str(uuid.uuid4())
        result = writer.write(s.facts)
        attempt = record(session, s, user, writer, generation_id, 1, result)
        if result.outcome == "api_error":  # the SDK already retried
            return unavailable("busy", s)
        if result.outcome != "drafted":
            result = writer.write(s.facts, previous_failure=FAILURE_NOTES[result.outcome])
            attempt = record(session, s, user, writer, generation_id, 2, result)
        if result.outcome == "drafted":
            return from_attempt(attempt, cached=False, facts=s.facts)
        return unavailable("busy" if result.outcome == "api_error" else result.outcome, s)


def lookup(session: Session, writer_model: str, s: Subject) -> ReportOut:
    hit = cached(session, s, writer_model)
    if hit is None:
        return ReportOut(status="none", validated=False, facts_hash=s.facts_hash)
    return from_attempt(hit, cached=True, facts=s.facts)
