"""Contract signing dates from Transfermarkt profiles (mock transport, never the live API).

Our players come from tests/fpl_payload.py; links 101 Striker, 102 Mover,
103 Keeper and 104 Forward are added by hand.
"""

from datetime import date

import httpx
import pytest
from sqlalchemy import select

from app.ingest.fpl import load
from app.ingest.transfermarkt import load_transfermarkt
from app.ingest.transfermarkt_profiles import (
    CacheMiss,
    fetch_profiles,
    load_profiles,
    parse_profile,
    refuse,
)
from app.models import (
    Player,
    PlayerContract,
    PlayerContractSnapshot,
    PlayerPosition,
    PlayerSourceId,
    SourceSnapshot,
)
from tests import fpl_payload as fpl
from tests import transfermarkt_payload as bulk

BASE = "http://127.0.0.1:8100"


def profile(joined, expires, renewed=None, retired=False, position=None):
    return {
        "id": "x",
        "isRetired": retired,
        "position": position,
        "club": {
            "id": "11",
            "name": "Arsenal FC",
            "joined": joined,
            "contractExpires": expires,
            "lastContractRenewal": renewed,
        },
    }


PROFILES = {
    "101": profile(  # joined, never renewed
        "2024-07-04",
        "2028-06-30",
        position={"main": "Centre-Forward", "other": ["Second Striker", "Centre-Forward"]},
    ),
    "102": profile(  # renewed later
        "2020-01-01",
        "2030-06-30",
        renewed="2025-09-01",
        position={"main": "Centre-Back", "other": []},
    ),
    "104": profile("2023-08-01", None, position={"main": "Left Winger"}),  # no contract
    # 103: 404
}


class FakeApi:
    def __init__(self):
        self.calls: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request.url.path)
        tid = request.url.path.split("/")[2]
        if tid in PROFILES:
            return httpx.Response(200, json=PROFILES[tid])
        return httpx.Response(404, json={"detail": "not found"})


@pytest.fixture
def ours(session_factory):
    with session_factory() as session, session.begin():
        load(session, fpl.bootstrap(), fpl.FIXTURES, fpl.HISTORIES)
        ids = {p.display_name: p.id for p in session.scalars(select(Player))}
        for name, tid in (
            ("Striker", "101"),
            ("Mover", "102"),
            ("Keeper", "103"),
            ("Forward", "104"),
        ):
            session.add(
                PlayerSourceId(player_id=ids[name], source="transfermarkt", external_id=tid)
            )
    return ids


def run(session_factory, cache, api, day=date(2026, 11, 22)):
    with session_factory() as session:
        fetched = fetch_profiles(
            session, base_url=BASE, cache_root=cache, today=day,
            transport=httpx.MockTransport(api), sleep=lambda s: None,
        )  # fmt: skip
    with session_factory() as session, session.begin():
        return load_profiles(session, fetched)


def contracts(session_factory):
    with session_factory() as session:
        return {
            c.player_id: (c.expires_on, c.joined_on, c.renewed_on, c.signed_on)
            for c in session.scalars(select(PlayerContract))
        }


def test_signed_on_is_the_later_of_joined_and_renewed():
    assert parse_profile(profile("2020-01-01", "2030-06-30", "2025-09-01"))["signed_on"] == date(
        2025, 9, 1
    )
    assert parse_profile(profile("2024-07-04", "2028-06-30"))["signed_on"] == date(2024, 7, 4)
    assert parse_profile(profile(None, "2028-06-30"))["signed_on"] is None
    with pytest.raises(ValueError):
        parse_profile(profile("04/07/2024", "2028-06-30"))


def test_load_stores_dated_contracts_and_counts_skips(session_factory, ours, tmp_path):
    summary = run(session_factory, tmp_path, FakeApi())
    assert summary == {
        "requests": 4,
        "reused_from_cache": 0,
        "linked_players": 4,
        "profiles": 3,
        "contracts_seen": 2,
        "contracts_written": 2,
        "contract_snapshots_written": 2,
        "with_signing_date": 2,
        "positions_seen": 3,  # 104 has a position but no contract
        "positions_written": 3,
        "profiles_without_position": 0,
        "skipped": {"profile_not_found": 1, "no_contract_expiry": 1},
    }
    with session_factory() as session:
        stored = {
            p.player_id: (p.main_position, p.other_positions)
            for p in session.scalars(select(PlayerPosition))
        }
    assert stored == {
        ours["Striker"]: ("Centre-Forward", ["Second Striker"]),  # the main isn't repeated
        ours["Mover"]: ("Centre-Back", []),
        ours["Forward"]: ("Left Winger", []),
    }
    assert contracts(session_factory) == {
        ours["Striker"]: (date(2028, 6, 30), date(2024, 7, 4), None, date(2024, 7, 4)),
        ours["Mover"]: (date(2030, 6, 30), date(2020, 1, 1), date(2025, 9, 1), date(2025, 9, 1)),
    }
    folder = tmp_path / "2026-11-22"
    assert sorted(p.name for p in (folder / "profiles").iterdir()) == [
        "101.json", "102.json", "103.404", "104.json",
    ]  # fmt: skip


def test_rerun_same_day_makes_no_requests_and_writes_nothing(session_factory, ours, tmp_path):
    run(session_factory, tmp_path, FakeApi())
    api = FakeApi()
    summary = run(session_factory, tmp_path, api)
    assert api.calls == [] and summary["contracts_written"] == 0
    assert summary["contract_snapshots_written"] == 0
    assert summary["positions_written"] == 0


def history(session_factory):
    with session_factory() as session:
        return sorted(
            (c.player_id, c.captured_on, c.expires_on)
            for c in session.scalars(select(PlayerContractSnapshot))
        )


def test_each_day_adds_a_dated_capture_and_keeps_earlier_ones(session_factory, ours, tmp_path):
    run(session_factory, tmp_path, FakeApi())
    saved = PROFILES["101"]
    PROFILES["101"] = profile("2024-07-04", "2031-06-30", renewed="2026-12-01")
    try:
        summary = run(session_factory, tmp_path, FakeApi(), day=date(2026, 12, 22))
    finally:
        PROFILES["101"] = saved
    assert summary["contract_snapshots_written"] == 2
    s, m = ours["Striker"], ours["Mover"]
    assert history(session_factory) == [
        (s, date(2026, 11, 22), date(2028, 6, 30)),
        (s, date(2026, 12, 22), date(2031, 6, 30)),
        (m, date(2026, 11, 22), date(2030, 6, 30)),
        (m, date(2026, 12, 22), date(2030, 6, 30)),
    ]
    # The current contract follows the latest run.
    assert contracts(session_factory)[s][0] == date(2031, 6, 30)


def test_a_signing_date_after_the_fetch_day_is_skipped(session_factory, ours, tmp_path):
    summary = run(session_factory, tmp_path, FakeApi(), day=date(2025, 1, 1))
    # Striker joined 2024-07-04 (fine); the Mover renewal on 2025-09-01 is after the day.
    assert summary["skipped"]["signed_after_fetch_day"] == 1
    assert [p for p, *_ in history(session_factory)] == [ours["Striker"]]


def test_reloading_a_day_from_cache_makes_no_requests(session_factory, ours, tmp_path):
    run(session_factory, tmp_path, FakeApi())
    with session_factory() as session:
        fetched = fetch_profiles(
            session, base_url=BASE, cache_root=tmp_path, today=date(2026, 11, 22),
            transport=httpx.MockTransport(refuse),
        )  # fmt: skip
        assert fetched.stats["requests"] == 0
        with pytest.raises(CacheMiss):
            fetch_profiles(
                session, base_url=BASE, cache_root=tmp_path, today=date(2026, 11, 23),
                transport=httpx.MockTransport(refuse),
            )  # fmt: skip


def test_the_frozen_bulk_load_never_overwrites_a_profile_contract(session_factory, ours, tmp_path):
    run(session_factory, tmp_path / "live", FakeApi())
    with session_factory() as session, session.begin():
        # The bulk dataset says Striker's contract ends 2028-06-30 too, Keeper 2027.
        summary = load_transfermarkt(session, bulk.write_snapshot(tmp_path / "bulk"))
    assert summary["contracts_kept_from_live_api"] == 1  # Striker
    with session_factory() as session:
        striker = session.scalar(
            select(PlayerContract).where(PlayerContract.player_id == ours["Striker"])
        )
        assert striker.signed_on == date(2024, 7, 4)
        assert session.get(SourceSnapshot, striker.snapshot_id).dataset == (
            "felipeall/transfermarkt-api"
        )
