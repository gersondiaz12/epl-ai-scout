"""POST /reports and GET /reports/lookup against the fixture FPL league
(Arsenal's ST need, as in test_engine_targets.test_endpoint), with Claude
replaced by a fake writer. Every draft goes through the grounding validator;
only a passed draft becomes a report."""

from datetime import UTC, datetime

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select

from app.config import settings
from app.ingest.fpl import load
from app.main import app
from app.models import (
    Club,
    Player,
    PlayerPosition,
    ReportAttempt,
    ReportRejectedClaim,
    ScoutingReport,
    SourceSnapshot,
)
from app.reports.claude import PROMPT_VERSION, WriterResult, get_report_writer
from app.reports.schemas import SCHEMA_VERSION, ReportDraft
from tests import fpl_payload as fpl
from tests.test_auth import api, bearer, token  # noqa: F401 (api is a fixture)

DRAFT = ReportDraft.model_validate(
    {
        "headline": "A strong fit.",
        "summary": "He ranks first.",
        "strengths": ["Fits."],
        "concerns": [],
        "claims": [],
    }
)


def drafted(model="claude-opus-5-5"):
    return WriterResult("drafted", DRAFT, model, 1000, 300)


class FakeWriter:
    model = "claude-opus-5-5"

    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    def write(self, facts, previous_failure=None):
        self.calls.append((facts, previous_failure))
        r = self.results.pop(0)
        return r(facts) if callable(r) else r


def grounded(facts):
    """A draft citing the real rank from the facts it was given."""
    rank = facts["values"]["decision.rank"]
    return WriterResult(
        "drafted",
        ReportDraft.model_validate(
            {
                "headline": f"Ranked #{rank} for the need.",
                "summary": "A strong fit.",
                "strengths": ["Fits."],
                "concerns": [],
                "claims": [
                    {
                        "field": "decision.rank",
                        "text": f"#{rank}",
                        "value": rank,
                        "quote": f"Ranked #{rank}",
                    }
                ],
            }
        ),
        "claude-opus-5-5",
        1000,
        300,
    )


def invented(facts):
    """A draft with a statistic the facts don't have."""
    return WriterResult(
        "drafted",
        ReportDraft.model_validate(
            {
                "headline": "A strong fit.",
                "summary": "He has scored 12 goals.",
                "strengths": ["Fits."],
                "concerns": [],
                "claims": [
                    {"field": "player.goals", "text": "12", "value": 12, "quote": "scored 12 goals"}
                ],
            }
        ),
        "claude-opus-5-5",
        1000,
        300,
    )


@pytest.fixture
def league(session_factory):
    with session_factory() as session, session.begin():
        load(session, fpl.bootstrap(), fpl.FIXTURES, fpl.HISTORIES)
        snap = SourceSnapshot(
            source="transfermarkt",
            dataset="test",
            version="v1",
            files={},
            retrieved_at=datetime(2026, 11, 30, tzinfo=UTC),
        )
        session.add(snap)
        session.flush()
        ids = {p.display_name: p.id for p in session.scalars(select(Player))}
        for name in ("Striker", "Forward"):
            session.add(
                PlayerPosition(
                    player_id=ids[name],
                    source="transfermarkt",
                    main_position="Centre-Forward",
                    other_positions=[],
                    snapshot_id=snap.id,
                )
            )
    return ids


@pytest.fixture
def use_writer():
    def install(writer):
        app.dependency_overrides[get_report_writer] = lambda: writer
        return writer

    yield install
    app.dependency_overrides.pop(get_report_writer, None)


def ask(api, player_id, user="user-a", role="scout", slug="arsenal", slot="ST"):  # noqa: F811
    return api.post(
        "/reports",
        json={"player_id": player_id, "club_slug": slug, "slot": slot},
        headers=bearer(token(sub=user, role=role)),
    )


def attempts(session_factory):
    with session_factory() as s:
        return s.scalars(select(ReportAttempt).order_by(ReportAttempt.id)).all()


def reports_count(session_factory):
    with session_factory() as s:
        return s.scalar(select(func.count()).select_from(ScoutingReport))


def test_signed_out_is_refused(api, league):  # noqa: F811
    r = api.post(
        "/reports", json={"player_id": league["Forward"], "club_slug": "arsenal", "slot": "ST"}
    )
    assert r.status_code == 401
    assert api.get("/reports/lookup").status_code == 401


def test_inputs_are_checked_on_the_server(api, league, use_writer):  # noqa: F811
    writer = use_writer(FakeWriter())
    assert ask(api, league["Forward"], slot="XX").status_code == 422
    assert ask(api, league["Forward"], slug="nowhere-fc").status_code == 404
    # Striker plays for Arsenal, so isn't a candidate for Arsenal's need.
    r = ask(api, league["Striker"])
    assert r.status_code == 404 and "isn't ranked" in r.json()["detail"]
    extra = api.post(
        "/reports",
        headers=bearer(token()),
        json={"player_id": 1, "club_slug": "arsenal", "slot": "ST", "score": 1},
    )
    assert extra.status_code == 422  # no client-supplied data accepted
    assert writer.calls == []


def test_a_passed_draft_is_stored_as_a_report_and_then_served_from_cache(
    api,  # noqa: F811
    league,
    use_writer,
    session_factory,
):
    writer = use_writer(FakeWriter(drafted()))
    r = ask(api, league["Forward"])
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "ready" and out["validated"] is True
    assert out["cached"] is False
    assert out["report"]["headline"] == "A strong fit."
    assert out["facts"]["values"]["player.name"] == "Forward Test"
    assert out["model_requested"] == out["model_served"] == "claude-opus-5-5"
    assert out["prompt_version"] == "r2" and out["schema_version"] == 2

    # The input was built on the server: the facts the writer got are the ones returned.
    assert writer.calls[0][0] == out["facts"]

    [a] = attempts(session_factory)
    assert (a.user_sub, a.user_role, a.validation_status) == ("user-a", "scout", "passed")
    assert a.draft["headline"] == "A strong fit." and a.facts_hash == out["facts_hash"]
    assert reports_count(session_factory) == 1

    again = ask(api, league["Forward"], user="user-b")
    assert again.json()["cached"] is True and again.json()["attempt_id"] == a.id
    assert len(writer.calls) == 1

    look = api.get(
        "/reports/lookup",
        headers=bearer(token()),
        params={"player_id": league["Forward"], "club_slug": "arsenal", "slot": "ST"},
    )
    assert look.json()["status"] == "ready" and look.json()["validated"] is True


def test_lookup_never_generates(api, league, use_writer):  # noqa: F811
    writer = use_writer(FakeWriter())
    r = api.get(
        "/reports/lookup",
        headers=bearer(token()),
        params={"player_id": league["Forward"], "club_slug": "arsenal", "slot": "ST"},
    )
    assert r.json()["status"] == "none" and writer.calls == []


def test_a_failed_attempt_is_stored_and_retried_once_naming_the_failure(
    api,  # noqa: F811
    league,
    use_writer,
    session_factory,
):
    writer = use_writer(
        FakeWriter(
            WriterResult("refused", None, "claude-opus-5-5", 50, 5, "refusal (none)"),
            drafted("claude-opus-5"),
        )
    )
    out = ask(api, league["Forward"]).json()
    assert out["status"] == "ready" and out["model_served"] == "claude-opus-5"
    assert writer.calls[1][1] == "it was declined."
    a1, a2 = attempts(session_factory)
    assert (a1.attempt_number, a1.validation_status, a1.draft) == (1, "refused", None)
    assert (a2.attempt_number, a2.validation_status) == (2, "passed")
    assert a1.generation_id == a2.generation_id


def test_two_failures_mean_unavailable(api, league, use_writer, session_factory):  # noqa: F811
    use_writer(
        FakeWriter(
            WriterResult("unparseable", None, "claude-opus-5-5", 1, 1, "bad"),
            WriterResult("truncated", None, "claude-opus-5-5", 1, 1, "max"),
        )
    )
    out = ask(api, league["Forward"]).json()
    assert out == {**out, "status": "unavailable", "validated": False, "reason": "truncated"}
    assert out["report"] is None
    assert [a.validation_status for a in attempts(session_factory)] == ["unparseable", "truncated"]


def test_an_api_error_is_not_retried(api, league, use_writer, session_factory):  # noqa: F811
    writer = use_writer(FakeWriter(WriterResult("api_error", detail="HTTP 529")))
    out = ask(api, league["Forward"]).json()
    assert (out["status"], out["reason"]) == ("unavailable", "busy")
    [a] = attempts(session_factory)
    assert (a.validation_status, a.model_served, a.error_detail) == ("api_error", None, "HTTP 529")
    assert len(writer.calls) == 1


def test_no_key_means_unavailable_without_a_call(api, league, session_factory, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "anthropic_api_key", None)
    out = ask(api, league["Forward"]).json()
    assert (out["status"], out["reason"]) == ("unavailable", "not_configured")
    assert attempts(session_factory) == []


def test_generations_are_rate_limited_per_user_but_cache_hits_are_free(
    api,  # noqa: F811
    league,
    use_writer,
    monkeypatch,
):
    monkeypatch.setattr(settings, "report_limit_per_hour", 1)
    use_writer(FakeWriter(drafted()))
    assert ask(api, league["Forward"]).json()["cached"] is False
    assert ask(api, league["Forward"]).json()["cached"] is True  # still served

    # A different report key needs a new generation: over the limit.
    monkeypatch.setattr(settings, "report_model", "claude-sonnet-5-5")
    other = FakeWriter(drafted())
    other.model = "claude-sonnet-5-5"
    use_writer(other)
    r = ask(api, league["Forward"])
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0
    assert other.calls == []
    # Another scout has their own allowance.
    assert ask(api, league["Forward"], user="user-b").status_code == 200


def test_the_global_daily_cap_applies_to_everyone(api, league, use_writer, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "report_limit_global_per_day", 0)
    use_writer(FakeWriter(drafted()))
    assert ask(api, league["Forward"]).status_code == 429


def test_the_api_key_never_leaves_apps_api(api, league, use_writer, session_factory, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "anthropic_api_key", SecretStr("sk-ant-SENTINEL-KEY"))
    use_writer(FakeWriter(drafted()))
    r = ask(api, league["Forward"])
    assert "SENTINEL" not in r.text
    for a in attempts(session_factory):
        assert "SENTINEL" not in str(a.draft) + str(a.error_detail)


def test_concurrent_requests_for_one_report_make_one_call(
    api,  # noqa: F811
    league,
    use_writer,
    session_factory,
):
    import threading
    import time

    class SlowWriter(FakeWriter):
        def write(self, facts, previous_failure=None):
            time.sleep(0.5)
            return super().write(facts, previous_failure)

    writer = use_writer(SlowWriter(drafted(), drafted()))
    results = {}

    def go(user):
        results[user] = ask(api, league["Forward"], user=user).json()

    threads = [threading.Thread(target=go, args=(u,)) for u in ("user-a", "user-b")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(writer.calls) == 1
    assert sorted(r["cached"] for r in results.values()) == [False, True]
    assert len(attempts(session_factory)) == 1


# ---------- The grounding validator in the flow ----------


def test_a_grounded_number_passes(api, league, use_writer, session_factory):  # noqa: F811
    use_writer(FakeWriter(grounded))
    out = ask(api, league["Forward"]).json()
    assert out["status"] == "ready" and out["validated"] is True
    rank = out["facts"]["values"]["decision.rank"]
    assert out["report"]["headline"] == f"Ranked #{rank} for the need."
    assert reports_count(session_factory) == 1


def test_a_rejected_draft_is_logged_and_retried_naming_its_failures(
    api,  # noqa: F811
    league,
    use_writer,
    session_factory,
    caplog,
):
    writer = use_writer(FakeWriter(invented, grounded))
    with caplog.at_level("WARNING", logger="app.reports.service"):
        out = ask(api, league["Forward"]).json()
    assert out["status"] == "ready" and out["validated"] is True
    # The retry named the failure.
    note = writer.calls[1][1]
    assert 'unknown_field: field player.goals, wrote "12"' in note
    # The offending claim was logged.
    assert any("unknown_field" in r.message and "player.goals" in r.message for r in caplog.records)
    a1, a2 = attempts(session_factory)
    assert (a1.validation_status, a2.validation_status) == ("rejected", "passed")
    with session_factory() as db:
        [row] = db.scalars(select(ReportRejectedClaim)).all()
    assert row.attempt_id == a1.id
    assert (row.code, row.field, row.written_text, row.claimed_value) == (
        "unknown_field",
        "player.goals",
        "12",
        12,
    )
    assert a1.draft["summary"] == "He has scored 12 goals."  # kept for audit
    with session_factory() as s:
        [report] = s.scalars(select(ScoutingReport)).all()
        assert report.attempt_id == a2.id


def test_two_rejected_drafts_mean_unavailable_and_nothing_is_shown(
    api,  # noqa: F811
    league,
    use_writer,
    session_factory,
):
    use_writer(FakeWriter(invented, invented))
    out = ask(api, league["Forward"]).json()
    assert (out["status"], out["validated"], out["reason"]) == ("unavailable", False, "rejected")
    assert out["report"] is None
    assert [a.validation_status for a in attempts(session_factory)] == ["rejected", "rejected"]
    assert reports_count(session_factory) == 0
    # Nothing cached: the lookup reports the stored outcome, with no draft.
    look = lookup(api, league["Forward"]).json()
    assert (look["status"], look["reason"], look["attempt_number"]) == (
        "unavailable",
        "rejected",
        2,
    )
    assert look["report"] is None and look["facts"] is None and look["validated"] is False


# ---------- Stored state for the lookup: generating, retrying, unavailable ----------


def lookup(api, player_id, user="user-a"):  # noqa: F811
    return api.get(
        "/reports/lookup",
        headers=bearer(token(sub=user)),
        params={"player_id": player_id, "club_slug": "arsenal", "slot": "ST"},
    )


def run_blocked(api, player_id, entered):  # noqa: F811
    """POST in a thread; `entered` is set when the blocking write starts."""
    import threading

    out = {}
    t = threading.Thread(target=lambda: out.update(r=ask(api, player_id).json()))
    t.start()
    assert entered.wait(10), "the writer was never called"
    return t, out


def test_the_lookup_shows_generating_then_retrying_while_a_report_is_written(
    api,  # noqa: F811
    league,
    use_writer,
):
    import threading

    entered = [threading.Event(), threading.Event()]
    release = [threading.Event(), threading.Event()]

    class Blocking(FakeWriter):
        def write(self, facts, previous_failure=None):
            n = len(self.calls)
            entered[n].set()
            assert release[n].wait(10)
            return super().write(facts, previous_failure)

    use_writer(Blocking(invented, grounded))
    t, out = run_blocked(api, league["Forward"], entered[0])
    look = lookup(api, league["Forward"], user="user-b").json()  # another scout looks
    assert (look["status"], look["report"], look["attempt_number"]) == ("generating", None, None)

    release[0].set()  # attempt 1 is rejected and stored; the retry starts
    assert entered[1].wait(10)
    look = lookup(api, league["Forward"]).json()
    assert (look["status"], look["attempt_number"], look["report"]) == ("retrying", 1, None)

    release[1].set()
    t.join(10)
    assert out["r"]["status"] == "ready"
    look = lookup(api, league["Forward"]).json()
    assert (look["status"], look["validated"]) == ("ready", True)


def test_an_older_failed_attempt_doesnt_read_as_retrying(
    api,  # noqa: F811
    league,
    use_writer,
):
    import threading

    use_writer(FakeWriter(WriterResult("api_error", detail="HTTP 529")))
    ask(api, league["Forward"])  # an earlier run that ended with attempt 1 stored
    assert lookup(api, league["Forward"]).json()["reason"] == "busy"

    entered, release = threading.Event(), threading.Event()

    class Blocking(FakeWriter):
        def write(self, facts, previous_failure=None):
            entered.set()
            assert release.wait(10)
            return super().write(facts, previous_failure)

    use_writer(Blocking(grounded))
    t, _ = run_blocked(api, league["Forward"], entered)
    assert lookup(api, league["Forward"]).json()["status"] == "generating"
    release.set()
    t.join(10)


def test_an_unvalidated_draft_is_never_served(api, league, session_factory):  # noqa: F811
    """A draft stored before the validator existed is reported as unavailable,
    and its prose never leaves the API."""
    look = lookup(api, league["Forward"]).json()
    assert look["status"] == "none"
    with session_factory() as s, s.begin():
        s.add(
            ReportAttempt(
                generation_id="00000000-0000-0000-0000-000000000001",
                attempt_number=1,
                user_sub="user-a",
                user_role="scout",
                player_id=league["Forward"],
                club_id=s.scalar(select(Club.id).where(Club.slug == "arsenal")),
                slot="ST",
                facts_hash=look["facts_hash"],
                config_version="abcdef123456",
                as_of=datetime(2026, 12, 1).date(),
                prompt_version=PROMPT_VERSION,
                schema_version=SCHEMA_VERSION,
                model_requested=settings.report_model,
                model_served=settings.report_model,
                validation_status="unvalidated",
                draft=invented({}).draft.model_dump(),
            )
        )
    r = lookup(api, league["Forward"])
    out = r.json()
    assert (out["status"], out["reason"], out["report"]) == ("unavailable", "unvalidated", None)
    assert "12 goals" not in r.text


# ---------- A scout's own history ----------


def mine(api, user="user-a"):  # noqa: F811
    return api.get("/reports/mine", headers=bearer(token(sub=user)))


def test_history_lists_only_the_signed_in_scouts_generations(api, league, use_writer):  # noqa: F811
    use_writer(FakeWriter(invented, invented, grounded))
    ask(api, league["Forward"], user="user-a")  # two rejected drafts: unavailable
    ask(api, league["Forward"], user="user-b")  # user-b's generation passes

    a = mine(api, "user-a").json()
    assert a["total"] == 1
    [item] = a["items"]
    assert item["subject"]["player_id"] == league["Forward"]
    assert (item["subject"]["club_slug"], item["subject"]["slot"]) == ("arsenal", "ST")
    assert item["subject"]["need_label"] == "Striker"
    assert (item["validation_status"], item["attempts"], item["report_id"]) == ("rejected", 2, None)

    b = mine(api, "user-b").json()
    [item] = b["items"]
    assert (item["validation_status"], item["attempts"]) == ("passed", 1)
    assert item["report_id"] is not None
    # Nothing from a draft is listed.
    assert "goals" not in mine(api, "user-a").text

    assert mine(api, "user-c").json() == {"items": [], "total": 0, "limit": 100}


def test_a_stored_report_opens_only_for_its_author(api, league, use_writer):  # noqa: F811
    use_writer(FakeWriter(grounded))
    ask(api, league["Forward"], user="user-a")
    [item] = mine(api, "user-a").json()["items"]
    rid = item["report_id"]

    r = api.get(f"/reports/{rid}", headers=bearer(token(sub="user-a"))).json()
    assert (r["status"], r["validated"], r["report_id"]) == ("ready", True, rid)
    assert r["subject"]["player_id"] == league["Forward"]
    assert r["report"]["headline"].startswith("Ranked #")

    # Another scout (who could still read it through the lookup for that need)
    # can't open it from history, and gets the same answer as a missing report.
    other = api.get(f"/reports/{rid}", headers=bearer(token(sub="user-b")))
    missing = api.get("/reports/999999", headers=bearer(token(sub="user-a")))
    assert other.status_code == missing.status_code == 404
    assert other.json() == missing.json()
    assert api.get(f"/reports/{rid}").status_code == 401
    assert api.get("/reports/mine").status_code == 401


def test_saved_reports_are_the_scouts_own_newest_checked_reports(api, league, use_writer):  # noqa: F811
    use_writer(FakeWriter(invented, invented, grounded))
    assert ask(api, league["Forward"], user="user-b").json()["status"] == "unavailable"
    assert ask(api, league["Forward"], user="user-a").json()["status"] == "ready"

    def saved(user):
        return api.get("/reports/mine/saved", headers=bearer(token(sub=user)))

    [item] = saved("user-a").json()["items"]
    assert item["subject"]["player_id"] == league["Forward"]
    assert (item["subject"]["club_slug"], item["subject"]["slot"]) == ("arsenal", "ST")
    [hist] = [i for i in mine(api).json()["items"] if i["validation_status"] == "passed"]
    assert item["report_id"] == hist["report_id"]
    # user-b's generation failed, and user-a's report isn't theirs.
    assert saved("user-b").json() == {"items": []}
    assert api.get("/reports/mine/saved").status_code == 401
