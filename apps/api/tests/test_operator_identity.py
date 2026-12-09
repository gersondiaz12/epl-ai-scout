"""The operator review queue (GET /operator/unmatched, the three decision
endpoints and GET /operator/match-decisions) against queues built by the real
matcher (fixtures from test_identity_matcher). Role checks for every
/operator route are in test_auth."""

from sqlalchemy import select

from app.identity.resolve import open_records, undo
from app.models import PlayerMatchDecision, PlayerSourceId, UnmatchedRecord
from tests.test_auth import api, bearer, token  # noqa: F401 (api is a fixture)
from tests.test_identity_matcher import RECORDS, SOURCE, links, ours, run  # noqa: F401

OP = bearer(token(sub="op-1", role="operator"))


def get_queue(api, **params):  # noqa: F811
    return api.get("/operator/unmatched", headers=OP, params=params)


def record(api, name):  # noqa: F811
    [r] = [i for i in get_queue(api).json()["items"] if i["name"] == name]
    return r


def post(api, record_id, action, **body):  # noqa: F811
    return api.post(f"/operator/unmatched/{record_id}/{action}", headers=OP, json=body)


def decisions(session_factory):
    with session_factory() as s:
        return [
            (d.decision, d.external_id, d.player_id, d.decided_by, d.superseded_by is None)
            for d in s.scalars(select(PlayerMatchDecision).order_by(PlayerMatchDecision.id))
        ]


def test_queue_lists_open_records_newest_first_with_candidates(api, session_factory, ours):  # noqa: F811
    run(session_factory)
    run(session_factory, RECORDS + [type(RECORDS[0])("107", ("Late Arrival",), None)])
    body = get_queue(api).json()
    assert body["sources"] == [{"source": "fpl", "open": 0}, {"source": SOURCE, "open": 5}]
    assert body["total"] == 5
    # The record first queued by the second run comes first.
    assert body["items"][0]["name"] == "Late Arrival"
    someone = record(api, "Someone Else")
    assert someone["side"] == "source_record" and someone["external_id"] == "104"
    [cand] = someone["candidates"]
    assert cand["player_id"] == ours["Forward"] and cand["key"] == str(ours["Forward"])
    assert cand["birth_date"] == "1995-03-03"
    assert someone["first_seen_at"] and someone["decisions"] == []

    assert get_queue(api, source=SOURCE).json()["total"] == 5
    assert get_queue(api, source="nowhere").status_code == 404
    assert get_queue(api, source="Bad Source!").status_code == 422


def test_confirming_a_match_is_a_manual_link_the_matcher_keeps(api, session_factory, ours):  # noqa: F811
    run(session_factory)
    someone = record(api, "Someone Else")
    r = post(api, someone["id"], "link", candidate_key=str(ours["Forward"]), reason="same person")
    assert r.status_code == 200
    [made] = r.json()["items"]
    assert (made["decision"], made["external_id"], made["player_id"]) == (
        "link",
        "104",
        ours["Forward"],
    )
    assert made["decided_by"] == "operator:op-1" and made["player_name"] == "Forward Test"
    assert links(session_factory)[ours["Forward"]] == ("104", "manual")

    # Until the next run the record stays open, showing who decided.
    [d] = record(api, "Someone Else")["decisions"]
    assert (d["decision"], d["decided_by"], d["active"]) == ("link", "operator:op-1", True)

    # The next matcher run keeps the manual link and closes both records.
    run(session_factory)
    assert links(session_factory)[ours["Forward"]] == ("104", "manual")
    names = {i["name"] for i in get_queue(api).json()["items"]}
    assert "Someone Else" not in names and "Forward Test" not in names


def test_rejecting_all_candidates_writes_one_reject_each(api, session_factory, ours):  # noqa: F811
    run(session_factory)
    forward = record(api, "Forward Test")
    keys = [c["key"] for c in forward["candidates"]]
    assert keys, "fixture: Forward should have candidates"
    r = post(api, forward["id"], "reject-candidates", reason="none of these is him")
    assert r.status_code == 200
    assert [(d["decision"], d["player_id"]) for d in r.json()["items"]] == [
        ("reject", ours["Forward"])
    ] * len(keys)
    assert {d["external_id"] for d in r.json()["items"]} == set(keys)
    run(session_factory)
    assert ours["Forward"] not in links(session_factory)


def test_out_of_scope_stops_queueing_either_side(api, session_factory, ours):  # noqa: F811
    run(session_factory)
    other = record(api, "Other Squad")  # a source record, no candidates
    keeper = record(api, "Keeper Test")  # one of our players
    assert post(api, other["id"], "out-of-scope", reason="not a PL player").status_code == 200
    assert post(api, keeper["id"], "out-of-scope", reason="no TM profile").status_code == 200
    assert [d[:3] for d in decisions(session_factory)] == [
        ("no_match", "106", None),
        ("no_match", None, ours["Keeper"]),
    ]
    run(session_factory)
    names = {i["name"] for i in get_queue(api).json()["items"]}
    assert not names & {"Other Squad", "Keeper Test"}


def test_inputs_are_checked_on_the_server(api, session_factory, ours):  # noqa: F811
    run(session_factory)
    someone, other = record(api, "Someone Else"), record(api, "Other Squad")
    # A player who isn't one of this record's candidates.
    assert (
        post(api, someone["id"], "link", candidate_key=str(ours["Striker"]), reason="x").status_code
        == 422
    )
    assert post(api, someone["id"], "link", candidate_key="104", reason="x").status_code == 422
    # A reason is required, and only the expected fields are accepted.
    assert post(api, someone["id"], "out-of-scope", reason="   ").status_code == 422
    assert post(api, someone["id"], "out-of-scope").status_code == 422
    assert post(api, someone["id"], "out-of-scope", reason="x", by="someone").status_code == 422
    # Nothing to reject; no such record.
    assert post(api, other["id"], "reject-candidates", reason="x").status_code == 422
    assert post(api, 999999, "out-of-scope", reason="x").status_code == 404
    assert decisions(session_factory) == []


def test_a_record_closed_by_a_later_run_cant_be_decided(api, session_factory, ours):  # noqa: F811
    run(session_factory)
    other = record(api, "Other Squad")
    run(session_factory, [r for r in RECORDS if r.key != "106"])  # it's gone from the source
    r = post(api, other["id"], "out-of-scope", reason="x")
    assert r.status_code == 409
    assert decisions(session_factory) == []


def test_decision_history_shows_who_and_when_including_superseded(api, session_factory, ours):  # noqa: F811
    run(session_factory)
    someone = record(api, "Someone Else")
    post(api, someone["id"], "link", candidate_key=str(ours["Forward"]), reason="looked right")
    post(api, someone["id"], "out-of-scope", reason="actually a different player")
    items = api.get("/operator/match-decisions", headers=OP).json()["items"]
    assert [(i["decision"], i["active"]) for i in items] == [("no_match", True), ("link", False)]
    assert all(i["decided_by"] == "operator:op-1" and i["decided_at"] for i in items)
    # The superseded manual link no longer protects the stored link.
    with session_factory() as s:
        row = s.scalar(select(PlayerSourceId).where(PlayerSourceId.player_id == ours["Forward"]))
        assert row is None or row.method != "manual"
        assert open_records(s, SOURCE)  # the queue itself is untouched until the next run
        assert s.scalar(select(UnmatchedRecord).where(UnmatchedRecord.id == someone["id"]))


def test_a_withdrawal_is_shown_as_one_not_as_a_new_decision(api, session_factory, ours):  # noqa: F811
    run(session_factory)
    other = record(api, "Other Squad")
    [made] = post(api, other["id"], "out-of-scope", reason="not ours").json()["items"]
    with session_factory() as s, s.begin():
        note = undo(s, made["id"], reason="mistake", by="ops-cli")
    items = api.get("/operator/match-decisions", headers=OP).json()["items"]
    assert [(i["id"], i["withdrawal"], i["withdraws"], i["active"]) for i in items] == [
        (note.id, True, made["id"], False),
        (made["id"], False, None, False),
    ]
    assert record(api, "Other Squad")["decisions"] == []  # nothing in force any more
