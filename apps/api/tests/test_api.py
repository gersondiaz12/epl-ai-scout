from datetime import date

import pytest
from sqlalchemy import select

from app.ingest.club_reference import PROMOTED
from app.ingest.fpl import load
from tests import fpl_payload as fpl


@pytest.fixture
def loaded(session_factory, client):
    """Load the synthetic payload, then return {name: player id}."""
    assert 9 in PROMOTED["2026-27"]  # the fixture's COV uses Coventry's real team code
    with session_factory() as session, session.begin():
        load(session, fpl.bootstrap(), fpl.FIXTURES, fpl.HISTORIES)
    squads = (
        client.get("/clubs/arsenal").json()["squad"]
        + client.get("/clubs/coventry-city").json()["squad"]
    )
    return {p["name"].split()[0]: p["player_id"] for p in squads}


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_current_season(client, loaded):
    assert client.get("/seasons/current").json() == {
        "label": "2026-27",
        "start_date": "2026-08-21",
        "end_date": "2027-05-30",
        "per90_min_minutes": 270,
    }


def test_club_list_summaries(client, loaded):
    clubs = {c["slug"]: c for c in client.get("/clubs").json()}
    assert set(clubs) == {"arsenal", "coventry-city"}
    assert clubs["coventry-city"]["promoted"] is True
    assert clubs["arsenal"]["ground"] == "Emirates Stadium"
    assert clubs["arsenal"]["squad_size"] == 2  # Striker and Mover
    assert clubs["arsenal"]["top_scorer"]["goals"] == 3
    assert clubs["coventry-city"]["top_scorer"] is None  # no goals scored


def test_squad_shows_each_clubs_share_of_a_transfer(client, loaded):
    ars = {p["name"].split()[0]: p for p in client.get("/clubs/arsenal").json()["squad"]}
    cov = {p["name"].split()[0]: p for p in client.get("/clubs/coventry-city").json()["squad"]}
    assert (ars["Mover"]["minutes"], ars["Mover"]["is_current_club"]) == (90, True)
    assert (cov["Mover"]["minutes"], cov["Mover"]["is_current_club"]) == (90, False)
    assert cov["Keeper"]["minutes"] == 0  # in the squad without having played


def test_squad_per90_is_null_under_threshold(client, loaded):
    ars = {p["name"].split()[0]: p for p in client.get("/clubs/arsenal").json()["squad"]}
    assert ars["Mover"]["per90"]["xg"] is None  # 90 minutes at ARS
    assert ars["Striker"]["per90"]["ga"] == pytest.approx(1.0)  # 3 goals in 270 minutes


def test_player_totals_span_both_clubs(client, loaded):
    player = client.get(f"/players/{loaded['Mover']}").json()
    assert player["club"]["slug"] == "arsenal"
    assert player["totals"]["minutes"] == 180
    assert [(c["club"]["slug"], c["is_current_club"]) for c in player["by_club"]] == [
        ("arsenal", True),
        ("coventry-city", False),
    ]


def test_percentiles_compare_only_the_same_position(client, loaded):
    striker = client.get(f"/players/{loaded['Striker']}").json()
    pct = striker["percentiles"]
    # Pool: the two forwards with 270+ minutes. The midfielder is excluded.
    assert pct["pool_size"] == 2
    goals = next(r for r in pct["rows"] if r["key"] == "goals")
    assert goals["percentile"] == pytest.approx(75)  # beats one, ties itself
    assert goals["per90"] == pytest.approx(1.0)


def test_percentiles_null_under_minutes_threshold(client, loaded):
    keeper = client.get(f"/players/{loaded['Keeper']}").json()
    assert keeper["percentiles"]["rows"] is None
    assert keeper["age"] is None  # no birth date in the source


@pytest.mark.parametrize(
    "url", ["/clubs/west-ham-united", "/players/999999", "/clubs?season=1999-00"]
)
def test_unknown_resources_404(client, loaded, url):
    assert client.get(url).status_code == 404


def test_in_form_ranks_by_form_above_the_minutes_threshold(client, loaded):
    body = client.get("/in-form").json()
    assert body["season"] == "2026-27"
    assert body["min_minutes"] == 270
    # Striker (270 mins) and Forward (360) qualify; Mover (180) and Keeper (0) don't.
    assert body["pool_size"] == 2
    assert body["without_form"] == 0
    assert body["form_updated_at"] is not None
    assert [(p["rank"], p["name"], p["form"]) for p in body["players"]] == [
        (1, "Striker Test", 6.5),
        (2, "Forward Test", -0.8),
    ]
    striker = body["players"][0]
    assert striker["club"]["slug"] == "arsenal"
    assert (striker["minutes"], striker["goals"], striker["per90"]["ga"]) == (270, 3, 1.0)


def test_in_form_ties_share_a_rank_and_minutes_order_them(client, session_factory):
    bootstrap = fpl.bootstrap()
    bootstrap["elements"][3]["form"] = "6.5"  # Forward level with Striker
    with session_factory() as session, session.begin():
        load(session, bootstrap, fpl.FIXTURES, fpl.HISTORIES)
    players = client.get("/in-form").json()["players"]
    assert [(p["rank"], p["name"]) for p in players] == [(1, "Forward Test"), (1, "Striker Test")]


def test_in_form_counts_but_does_not_rank_players_without_form(client, session_factory):
    bootstrap = fpl.bootstrap()
    bootstrap["elements"][3]["form"] = None
    with session_factory() as session, session.begin():
        load(session, bootstrap, fpl.FIXTURES, fpl.HISTORIES)
    body = client.get("/in-form").json()
    assert (body["pool_size"], body["without_form"]) == (1, 1)
    assert [p["name"] for p in body["players"]] == ["Striker Test"]


def test_in_form_limit(client, loaded):
    body = client.get("/in-form?limit=1").json()
    assert [p["name"] for p in body["players"]] == ["Striker Test"]
    assert body["pool_size"] == 2  # the pool is still counted in full
    assert client.get("/in-form?limit=0").status_code == 422
    assert client.get("/in-form?season=1999-00").status_code == 404


def test_position_lists_every_player_by_current_position(client, loaded):
    body = client.get("/positions/FWD").json()
    assert (body["season"], body["position"], body["min_minutes"]) == ("2026-27", "FWD", 270)
    # Forward 360 mins, Striker 270: most minutes first.
    assert [(p["name"], p["minutes"]) for p in body["players"]] == [
        ("Forward Test", 360),
        ("Striker Test", 270),
    ]
    assert body["players"][1]["per90"]["ga"] == 1.0


def test_position_includes_players_under_the_threshold_with_null_rates(client, loaded):
    keeper = client.get("/positions/GK").json()["players"]
    assert [(p["name"], p["minutes"]) for p in keeper] == [("Keeper Test", 0)]
    assert set(keeper[0]["per90"].values()) == {None}


def test_position_totals_span_clubs_and_show_the_current_club(client, loaded):
    (mover,) = client.get("/positions/MID").json()["players"]
    assert (mover["club"]["slug"], mover["minutes"], mover["appearances"]) == ("arsenal", 180, 2)


@pytest.mark.parametrize("url", ["/positions/XYZ", "/positions/fwd"])
def test_position_rejects_unknown_groups(client, loaded, url):
    assert client.get(url).status_code == 422


def test_position_unknown_season_404(client, loaded):
    assert client.get("/positions/GK?season=1999-00").status_code == 404


class FixedDate(date):
    @classmethod
    def today(cls):
        return cls(2026, 11, 17)  # Striker 26, Mover 28, Forward 31, Keeper unknown


@pytest.fixture
def search(client, session_factory, monkeypatch):
    """Load the payload with an accented name, and pin today's date for ages."""
    from app.routers import search as search_router

    monkeypatch.setattr(search_router, "date", FixedDate)
    bootstrap = fpl.bootstrap()
    striker = bootstrap["elements"][0]
    striker.update(first_name="Martin", second_name="Ødegaard", web_name="Ødegaard")
    with session_factory() as session, session.begin():
        load(session, bootstrap, fpl.FIXTURES, fpl.HISTORIES)
    return lambda params="": client.get(f"/players?{params}")


def names(response):
    return [p["name"] for p in response.json()["players"]]


@pytest.mark.parametrize("q", ["Odegaard", "odegaard", "ØDEGAARD", "martin ode", "Ødegaard"])
def test_search_is_accent_and_case_insensitive(search, q):
    assert names(search(f"q={q}")) == ["Martin Ødegaard"]


def test_search_without_query_lists_everyone_by_minutes(search):
    body = search().json()
    assert body["total"] == 4
    assert names(search()) == ["Forward Test", "Martin Ødegaard", "Mover Test", "Keeper Test"]


def test_search_filters_by_position(search):
    assert names(search("position=FWD")) == ["Forward Test", "Martin Ødegaard"]
    assert names(search("q=test&position=GK")) == ["Keeper Test"]


def test_search_age_range_is_inclusive_and_counts_unknown_ages(search):
    body = search("min_age=26&max_age=28").json()
    assert [(p["name"], p["age"]) for p in body["players"]] == [
        ("Martin Ødegaard", 26),
        ("Mover Test", 28),
    ]
    assert body["unknown_age_excluded"] == 1  # Keeper has no birth date
    assert search().json()["unknown_age_excluded"] == 0  # no age filter, nobody excluded


def test_search_combines_filters_and_reports_the_full_total(search):
    body = search("q=test&position=FWD&max_age=40&limit=1").json()
    assert body["total"] == 1
    assert names(search("limit=2")) == ["Forward Test", "Martin Ødegaard"]
    assert search("limit=2").json()["total"] == 4


def test_search_rows_carry_totals_across_clubs(search):
    (mover,) = search("q=mover").json()["players"]
    assert (mover["club"]["slug"], mover["minutes"], mover["appearances"]) == ("arsenal", 180, 2)


@pytest.mark.parametrize(
    "params", ["min_age=30&max_age=20", "min_age=10", "max_age=60", "position=XX"]
)
def test_search_rejects_bad_filters(search, params):
    assert search(params).status_code == 422


# ---------- Market value and the model estimate on the profile ----------


@pytest.fixture
def valued(session_factory, loaded):
    """A stored with_prev model, a 2025-26 prediction for Striker, and values."""
    from datetime import UTC, datetime

    from app.models import (
        PlayerMarketValue,
        PlayerSeasonTotals,
        Season,
        SourceSnapshot,
        ValuationModel,
        ValuationPrediction,
    )

    with session_factory() as session, session.begin():
        season = Season(label="2025-26")
        snap = SourceSnapshot(
            source="transfermarkt", dataset="test", version="v1", files={},
            retrieved_at=datetime(2026, 1, 1, tzinfo=UTC),
        )  # fmt: skip
        session.add_all([season, snap])
        session.flush()
        values = [
            PlayerMarketValue(
                player_id=loaded["Striker"], source="transfermarkt", valued_on=day,
                value_eur=eur, snapshot_id=snap.id,
            )
            for day, eur in ((date(2026, 6, 3), 30_000_000), (date(2026, 10, 7), 32_000_000))
        ]  # fmt: skip
        session.add_all(values)
        for name, minutes in (("Striker", 2400), ("Keeper", 100)):
            session.add(
                PlayerSeasonTotals(
                    player_id=loaded[name], season_id=season.id, source="fpl", minutes=minutes,
                    starts=0, goals=0, assists=0, xg=0, xa=0, xg_conceded=0, saves=0,
                    goals_conceded=0, clean_sheets=0, penalties_saved=0,
                )
            )  # fmt: skip
        model = ValuationModel(
            version="with_prev-20261130-abcdef12", variant="with_prev", algorithm="xgboost",
            library_versions={}, features=[], train_seasons=["2022-23", "2023-24"],
            validate_seasons=["2024-25"], test_seasons=["2025-26"], snapshot_rule={},
            data_fingerprint="0" * 64, params={}, search=[], best_iteration=10, seed=0,
            metrics={"test": {"model": {"by_position": {"FWD": {"n": 38, "mdape": 0.212}}}}},
            row_counts={}, passed=True, artifact=b"{}", artifact_sha256="1" * 64,
            is_active=True, trained_at=datetime(2026, 11, 30, tzinfo=UTC),
        )  # fmt: skip
        session.add(model)
        session.flush()
        session.add(
            ValuationPrediction(
                model_id=model.id, player_id=loaded["Striker"], season_id=season.id,
                snapshot_date=date(2026, 6, 30), split="test", features={},
                predicted_value_eur=41_600_000, actual_value_id=values[0].id,
                actual_value_eur=30_000_000, current_value_id=values[1].id,
                current_value_eur=32_000_000, current_valued_on=date(2026, 10, 7),
                bargain_eur=9_600_000, bargain_log=0.262,
            )
        )  # fmt: skip
    return loaded


def test_profile_without_a_model_says_so(client, loaded):
    p = client.get(f"/players/{loaded['Striker']}").json()
    assert p["market_value"] is None
    for key in ("valuation", "valuation_stats_only"):
        assert p[key]["unavailable_reason"] == "no_active_model"
        assert p[key]["predicted_value_eur"] is None


def test_profile_shows_the_stored_estimate_and_latest_value(client, valued):
    p = client.get(f"/players/{valued['Striker']}").json()
    assert p["market_value"] == {
        "value_eur": 32_000_000, "valued_on": "2026-10-07", "source": "transfermarkt",
    }  # fmt: skip
    assert p["valuation"] == {
        "model_version": "with_prev-20261130-abcdef12",
        "feature_season": "2025-26",
        "estimate_for": "2026-06-30",
        "typical_error": 0.212,
        "typical_error_rows": 38,
        "predicted_value_eur": 41_600_000,
        "current_value_eur": 32_000_000,
        "current_valued_on": "2026-10-07",
        "gap_eur": 9_600_000,
        "unavailable_reason": None,
    }


@pytest.mark.parametrize(
    ("name", "reason"), [("Keeper", "under_270_minutes"), ("Forward", "no_completed_season")]
)
def test_profile_says_why_there_is_no_estimate(client, valued, name, reason):
    v = client.get(f"/players/{valued[name]}").json()["valuation"]
    assert v["unavailable_reason"] == reason
    assert v["model_version"] == "with_prev-20261130-abcdef12"
    assert v["predicted_value_eur"] is None and v["gap_eur"] is None


def test_profile_shows_the_stats_only_model_beside_the_headline(client, session_factory, valued):
    from datetime import UTC, datetime

    from app.models import Season, ValuationModel, ValuationPrediction

    p = client.get(f"/players/{valued['Striker']}").json()
    assert p["valuation_stats_only"]["unavailable_reason"] == "no_active_model"
    with session_factory() as session, session.begin():
        headline = session.scalar(select(ValuationPrediction))
        season_id = session.scalar(select(Season.id).where(Season.label == "2025-26"))
        model = ValuationModel(
            version="no_prev-20261130-12345678", variant="no_prev", algorithm="xgboost",
            library_versions={}, features=[], train_seasons=["2022-23", "2023-24"],
            validate_seasons=["2024-25"], test_seasons=["2025-26"], snapshot_rule={},
            data_fingerprint="0" * 64, params={}, search=[], best_iteration=10, seed=0,
            metrics={"test": {"model": {"by_position": {"FWD": {"n": 38, "mdape": 0.308}}}}},
            row_counts={}, passed=True, artifact=b"{}", artifact_sha256="2" * 64,
            is_active=True, trained_at=datetime(2026, 11, 30, tzinfo=UTC),
        )  # fmt: skip
        session.add(model)
        session.flush()
        session.add(
            ValuationPrediction(
                model_id=model.id, player_id=valued["Striker"], season_id=season_id,
                snapshot_date=date(2026, 6, 30), split="test", features={},
                predicted_value_eur=28_000_000, actual_value_id=headline.actual_value_id,
                actual_value_eur=30_000_000, current_value_id=headline.current_value_id,
                current_value_eur=32_000_000, current_valued_on=date(2026, 10, 7),
                bargain_eur=-4_000_000, bargain_log=-0.134,
            )
        )  # fmt: skip
    p = client.get(f"/players/{valued['Striker']}").json()
    stats_only = p["valuation_stats_only"]
    assert stats_only["model_version"] == "no_prev-20261130-12345678"
    assert (stats_only["predicted_value_eur"], stats_only["gap_eur"]) == (28_000_000, -4_000_000)
    assert (stats_only["typical_error"], stats_only["typical_error_rows"]) == (0.308, 38)
    assert p["valuation"]["predicted_value_eur"] == 41_600_000  # the headline is unchanged
