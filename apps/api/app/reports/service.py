"""Report generation: trusted inputs, the cache, limits, attempts, the
grounding validator and the retry.

1. The input comes only from the server: the club and need from the database,
   today's ranking from app.engines.targets, and that player's row of it
   (app.reports.facts). Nothing about the player comes from the request.
2. The report key is (player, club, slot, facts_hash, model, prompt version,
   schema version). A validated report for the key is returned without a call.
3. Otherwise, under a per-user and a per-key advisory lock: check the rate
   limits, call Claude, and run every schema-valid draft through
   app.reports.validate. A draft passes only with no failures; it's then
   stored in scouting_reports. A rejected draft is stored with each rejected
   claim (and logged), and the call is retried once naming the failures. If
   the retry fails too, the answer is "unavailable". An API error isn't
   retried (the SDK already did).

No number from Claude reaches a scout unless the validator passed it.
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
from app.models import ReportAttempt, ReportRejectedClaim, ScoutingReport
from app.reports.claude import PROMPT_VERSION, ReportWriter, WriterResult
from app.reports.facts import build_facts, facts_hash
from app.reports.schemas import SCHEMA_VERSION, ReportDraft, ReportOut
from app.reports.validate import Failure, feedback, validate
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


# ---------- Cache (validated reports only) ----------


def cached(session: Session, s: Subject, model: str) -> ScoutingReport | None:
    player_id, club_id, slot, fhash, model, prompt, schema = s.key(model)
    return session.scalar(
        select(ScoutingReport).where(
            ScoutingReport.player_id == player_id,
            ScoutingReport.club_id == club_id,
            ScoutingReport.slot == slot,
            ScoutingReport.facts_hash == fhash,
            ScoutingReport.model_requested == model,
            ScoutingReport.prompt_version == prompt,
            ScoutingReport.schema_version == schema,
        )
    )


def ready(r: ScoutingReport, *, cached: bool) -> ReportOut:
    return ReportOut(
        status="ready",
        validated=r.validation_status == "passed",  # always, by constraint
        cached=cached,
        report=ReportDraft.model_validate(r.report),
        facts=r.facts,
        facts_hash=r.facts_hash,
        attempt_id=r.attempt_id,
        model_requested=r.model_requested,
        model_served=r.model_served,
        prompt_version=r.prompt_version,
        schema_version=r.schema_version,
        config_version=r.config_version,
        as_of=r.as_of,
        generated_at=r.created_at,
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


@dataclass
class Generation:
    session: Session
    s: Subject
    user: Principal
    writer: ReportWriter
    id: str

    def attempt(self, number: int, previous_failure: str | None) -> tuple[ReportAttempt, list]:
        """Call Claude once, validate a draft, store the attempt (and, if it
        passed, the report). Returns the attempt and its failures."""
        result: WriterResult = self.writer.write(self.s.facts, previous_failure)
        failures: list[Failure] = []
        if result.outcome == "drafted" and result.draft is not None:
            failures = validate(result.draft, self.s.facts)
            status = "rejected" if failures else "passed"
        else:
            status = result.outcome
        attempt = ReportAttempt(
            generation_id=self.id,
            attempt_number=number,
            user_sub=self.user.sub,
            user_role=self.user.role,
            player_id=self.s.player_id,
            club_id=self.s.club_id,
            slot=self.s.slot,
            facts_hash=self.s.facts_hash,
            config_version=self.s.config_version,
            as_of=self.s.as_of,
            prompt_version=PROMPT_VERSION,
            schema_version=SCHEMA_VERSION,
            model_requested=self.writer.model,
            model_served=result.model_served if status != "api_error" else None,
            validation_status=status,
            draft=result.draft.model_dump() if result.draft is not None else None,
            error_detail=None if status == "passed" else _detail(result, failures),
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            rejected_claims=[_row(f) for f in failures],
        )
        self.session.add(attempt)
        self.session.flush()
        log.info(
            "report attempt %s/%s player %s %s: %s",
            self.id, number, self.s.player_id, self.s.slot, status,
        )  # fmt: skip
        for f in failures:
            log.warning(
                "report claim rejected (attempt %s): %s field=%s wrote=%r expected=%s: %s",
                attempt.id, f.code, f.field, f.written_text, f.expected_value, f.offending_text,
            )  # fmt: skip
        if status == "passed":
            self.session.add(
                ScoutingReport(
                    player_id=self.s.player_id,
                    club_id=self.s.club_id,
                    slot=self.s.slot,
                    facts_hash=self.s.facts_hash,
                    facts=self.s.facts,
                    config_version=self.s.config_version,
                    as_of=self.s.as_of,
                    prompt_version=PROMPT_VERSION,
                    schema_version=SCHEMA_VERSION,
                    model_requested=self.writer.model,
                    model_served=result.model_served,
                    validation_status="passed",
                    attempt_id=attempt.id,
                    report=result.draft.model_dump(),
                    created_by=self.user.sub,
                )
            )
        self.session.commit()
        return attempt, failures


def _detail(result: WriterResult, failures: list[Failure]) -> str:
    if failures:
        return f"{len(failures)} failed check(s): " + ", ".join(sorted({f.code for f in failures}))
    return (result.detail or result.outcome)[:500]


def _row(f: Failure) -> ReportRejectedClaim:
    return ReportRejectedClaim(
        code=f.code,
        field=f.field,
        written_text=f.written_text,
        claimed_value=f.claimed_value,
        expected_value=f.expected_value,
        offending_text=f.offending_text[:600],
        detail=f.detail[:500],
    )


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
        return ready(hit, cached=True)

    key = "|".join(map(str, s.key(writer.model)))
    with advisory_locks(session, (USER_LOCK, user.sub), (KEY_LOCK, key)):
        session.expire_all()
        hit = cached(session, s, writer.model)  # written while we waited
        if hit is not None:
            return ready(hit, cached=True)
        check_limits(session, user.sub)

        gen = Generation(session, s, user, writer, str(uuid.uuid4()))
        attempt, failures = gen.attempt(1, None)
        status = attempt.validation_status
        if status not in ("passed", "api_error"):
            note = feedback(failures) if failures else FAILURE_NOTES[status]
            attempt, failures = gen.attempt(2, note)
            status = attempt.validation_status
        if status == "passed":
            return ready(cached(session, s, writer.model), cached=False)
        return unavailable("busy" if status == "api_error" else status, s)


def lookup(session: Session, writer_model: str, s: Subject) -> ReportOut:
    hit = cached(session, s, writer_model)
    if hit is None:
        return ReportOut(status="none", validated=False, facts_hash=s.facts_hash)
    return ready(hit, cached=True)
