"""The scouting report tables (migration 0011): what the database itself
refuses, so a report can never exist without a passed attempt behind it."""

import uuid
from collections.abc import Iterator
from datetime import date

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app import auth
from app.engines.config import SLOTS
from app.models import (
    REPORT_SLOTS,
    SCOUT_ROLES,
    Club,
    Player,
    ReportAttempt,
    ReportRejectedClaim,
    ScoutingReport,
)

FACTS_HASH = "a" * 64


def test_slots_and_roles_match_their_sources() -> None:
    assert REPORT_SLOTS == SLOTS
    assert SCOUT_ROLES == auth.ROLES


@pytest.fixture
def db(session_factory: sessionmaker[Session]) -> Iterator[tuple[Session, int, int]]:
    with session_factory() as session:
        club = Club(slug="thinfold", name="Thinfold", short_name="THN")
        player = Player(name="Cal Cool", display_name="Cool")
        session.add_all([club, player])
        session.commit()
        yield session, player.id, club.id


def attempt(player_id: int, club_id: int, **overrides) -> ReportAttempt:
    values = dict(
        generation_id=str(uuid.uuid4()),
        attempt_number=1,
        user_sub="user-a",
        user_role="scout",
        player_id=player_id,
        club_id=club_id,
        slot="RB",
        facts_hash=FACTS_HASH,
        config_version="abc123def456",
        as_of=date(2026, 12, 7),
        prompt_version="r1",
        schema_version=1,
        model_requested="claude-opus-5-5",
        model_served="claude-opus-5-5",
        validation_status="passed",
        draft={"headline": "x", "summary": "x", "strengths": [], "concerns": [], "claims": []},
        input_tokens=1000,
        output_tokens=300,
    )
    values.update(overrides)
    return ReportAttempt(**values)


def report(player_id: int, club_id: int, attempt_id: int, **overrides) -> ScoutingReport:
    values = dict(
        player_id=player_id,
        club_id=club_id,
        slot="RB",
        facts_hash=FACTS_HASH,
        facts={"decision.rank": 3},
        config_version="abc123def456",
        as_of=date(2026, 12, 7),
        prompt_version="r1",
        schema_version=1,
        model_requested="claude-opus-5-5",
        model_served="claude-opus-5-5",
        attempt_id=attempt_id,
        report={"headline": "x"},
        created_by="user-a",
    )
    values.update(overrides)
    return ScoutingReport(**values)


def refused(session: Session, obj) -> None:
    session.add(obj)
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_a_passed_attempt_can_back_a_report(db) -> None:
    session, player_id, club_id = db
    a = attempt(player_id, club_id)
    session.add(a)
    session.flush()
    r = report(player_id, club_id, a.id)
    session.add(r)
    session.commit()
    assert r.validation_status == "passed"


def test_a_report_needs_a_passed_attempt(db) -> None:
    session, player_id, club_id = db
    a = attempt(player_id, club_id, validation_status="rejected")
    session.add(a)
    session.commit()
    # Composite foreign key (attempt_id, 'passed') has no matching attempt row.
    refused(session, report(player_id, club_id, a.id))
    refused(session, report(player_id, club_id, 999_999))


def test_a_report_is_always_passed(db) -> None:
    session, player_id, club_id = db
    a = attempt(player_id, club_id, validation_status="rejected")
    session.add(a)
    session.commit()
    refused(session, report(player_id, club_id, a.id, validation_status="rejected"))


def test_one_report_per_cache_key(db) -> None:
    session, player_id, club_id = db
    a1 = attempt(player_id, club_id)
    a2 = attempt(player_id, club_id)
    session.add_all([a1, a2])
    session.flush()
    session.add(report(player_id, club_id, a1.id))
    session.commit()
    refused(session, report(player_id, club_id, a2.id))
    # A new prompt version or new data is a new key.
    session.add(report(player_id, club_id, a2.id, prompt_version="r2"))
    session.commit()


def test_one_report_per_attempt(db) -> None:
    session, player_id, club_id = db
    a = attempt(player_id, club_id)
    session.add(a)
    session.flush()
    session.add(report(player_id, club_id, a.id))
    session.commit()
    refused(session, report(player_id, club_id, a.id, facts_hash="b" * 64))


@pytest.mark.parametrize(
    "overrides",
    [
        {"validation_status": "maybe"},
        {"attempt_number": 3},
        {"slot": "XX"},
        {"user_role": "admin"},
        {"validation_status": "api_error"},  # api_error has no served model
        {"model_served": None},  # only api_error may lack one
        {"validation_status": "rejected", "draft": None},  # a validated draft is kept
    ],
)
def test_attempt_constraints(db, overrides: dict) -> None:
    session, player_id, club_id = db
    refused(session, attempt(player_id, club_id, **overrides))


def test_an_api_error_attempt_has_no_model_or_draft(db) -> None:
    session, player_id, club_id = db
    session.add(
        attempt(
            player_id,
            club_id,
            validation_status="api_error",
            model_served=None,
            draft=None,
            error_detail="overloaded",
            input_tokens=None,
            output_tokens=None,
        )
    )
    session.commit()


def test_two_attempts_per_generation_at_most_once_each(db) -> None:
    session, player_id, club_id = db
    gen = str(uuid.uuid4())
    session.add(attempt(player_id, club_id, generation_id=gen, validation_status="rejected"))
    session.add(attempt(player_id, club_id, generation_id=gen, attempt_number=2))
    session.commit()
    refused(session, attempt(player_id, club_id, generation_id=gen, attempt_number=2))


def test_rejected_claims_are_explicit_and_go_with_their_attempt(db) -> None:
    session, player_id, club_id = db
    a = attempt(player_id, club_id, validation_status="rejected")
    a.rejected_claims = [
        ReportRejectedClaim(
            code="value_mismatch",
            field="performance.candidate_percentile",
            written_text="65th",
            claimed_value=65,
            expected_value=63.0,
            offending_text="sits in the 65th percentile",
            detail="wrote 65th, the field is 63.0",
        ),
        ReportRejectedClaim(
            code="unclaimed_number",
            offending_text="three key passes",
            detail="a number in the prose with no claim",
        ),
    ]
    session.add(a)
    session.commit()
    assert session.scalar(select(func.count()).select_from(ReportRejectedClaim)) == 2

    refused(
        session,
        ReportRejectedClaim(
            attempt_id=a.id, code="looked_wrong", offending_text="x", detail="not a code"
        ),
    )

    session.delete(session.get(ReportAttempt, a.id))
    session.commit()
    assert session.scalar(select(func.count()).select_from(ReportRejectedClaim)) == 0


def test_a_validated_draft_must_be_a_json_object_even_from_raw_sql(db) -> None:
    session, player_id, club_id = db
    a = attempt(player_id, club_id, validation_status="rejected")
    session.add(a)
    session.commit()
    with pytest.raises(IntegrityError):
        session.execute(
            text("UPDATE report_attempts SET draft = 'null'::jsonb WHERE id = :id"), {"id": a.id}
        )
    session.rollback()


def test_unvalidated_drafts_are_kept_one_per_key_and_never_back_a_report(db) -> None:
    session, player_id, club_id = db
    refused(session, attempt(player_id, club_id, validation_status="unvalidated", draft=None))
    a = attempt(player_id, club_id, validation_status="unvalidated")
    session.add(a)
    session.commit()
    refused(session, attempt(player_id, club_id, validation_status="unvalidated"))
    refused(session, report(player_id, club_id, a.id))
    # A new data version is a new key.
    session.add(attempt(player_id, club_id, validation_status="unvalidated", facts_hash="c" * 64))
    session.commit()
