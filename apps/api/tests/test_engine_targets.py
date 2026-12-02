"""Target ranking engine: formulas, a fixture with hand-derived rankings,
determinism, weight sensitivity, own-club exclusion, and the endpoint.

The fixture is the six-club league from test_engine_needs (as_of 2026-12-01)
plus, for Thinfold's left-back need:
- Star (Calm, LB, every per-90 at 2, age 29, model says worth half: bargain_log -ln 2)
- Bargain (Steady, LB, per-90s at 1, age 25, model says worth double: +ln 2)
- Utility (Calm, main CB, also plays LB, per-90s at 1, age 25)
- Own (Thinfold, main CB, also plays LB): never a candidate
- Kid (Calm, LB, 200 minutes): excluded
The LB pool (main LB, 270+ minutes) is 13 players: twelve at 1 and Star at 2.
Star's percentile on each metric is (12 + 1/2)/13 = 96.2; the others'
(0 + 12/2)/13 = 46.2, so Thinfold's incumbent level is 46.2. No vectors, so
style is neutral (0.5) for everyone. Default weights .20/.30/.20/.15/.15:
- Bargain: fit 1, performance .5, style .5, age 1, value 1 -> 0.75
- Star: fit 1, performance 1, style .5, age (33-29)/6 = .666667, value 0 -> 0.7
- the ten baseline left-backs: 1, .5, .5, 1, .5 (no valuation) -> 0.675
- Utility: fit .5, performance .5 (46.2 on LB metrics), .5, 1, .5 -> 0.575
Order: Bargain, Star, the ten baseline LBs by player id, Utility.
"""

import math
import random
from dataclasses import replace
from datetime import date

import pytest

from app.engines import components as c
from app.engines import config
from app.engines.inputs import StyleIn, ValueIn
from app.engines.targets import club_targets
from tests.test_engine_needs import AS_OF, CLUBS, fixture_league, make

THINFOLD = 1
LN2 = math.log(2)


def value(bargain_log):
    """A Transfermarkt value of 10m and the model estimate that gives this gap."""
    predicted = round(10_000_000 * math.exp(bargain_log))
    return ValueIn("with_prev-test", predicted, 10_000_000, date(2026, 10, 7), bargain_log)


def target_league():
    league = fixture_league()
    extra = {
        "Star": make(9001, "Calm", "LB", 900, level=2.0, born=date(1997, 1, 1)),
        "Bargain": make(9002, "Steady", "LB", 900),
        "Utility": make(9003, "Calm", "CB", 900, others=("LB",)),
        "Own": make(9004, "Thinfold", "CB", 900, others=("LB",)),
        "Kid": make(9005, "Calm", "LB", 200),
    }
    league.players += [replace(p, name=n) for n, p in extra.items()]
    league.valuations = {9001: value(-LN2), 9002: value(LN2)}
    league.club_match_minutes = dict.fromkeys(league.clubs, 900)
    return league


def ranking(league=None, slot="LB", club=THINFOLD):
    return club_targets(league or target_league(), club, slot, AS_OF)


def names(out):
    return [r["name"] for r in out["candidates"]]


def scores(r):
    return {k: v["score"] for k, v in r["components"].items()}


# ---------- Formulas ----------


def test_formulas_by_hand():
    assert c.position_fit(True, 0.5) == 1.0 and c.position_fit(False, 0.5) == 0.5
    assert c.performance_vs(70, 40) == 0.8 and c.performance_vs(96.2, 46.2) == 1.0
    assert c.performance_vs(30, 50) == 0.3 and c.performance_vs(59, None) == 0.59
    bounds = config.AGE_FIT  # (18, 22, 27, 33)
    assert [c.age_fit(a, bounds) for a in (18, 20, 22, 27, 30, 33)] == [
        0.0, 0.5, 1.0, 1.0, 0.5, 0.0,
    ]  # fmt: skip
    assert c.value_gap(LN2, LN2) == 1.0 and c.value_gap(-LN2, LN2) == 0.0
    assert c.value_gap(0.0, LN2) == 0.5 and c.value_gap(LN2 / 2, LN2) == 0.75
    assert c.style([12.5, 93.0]) == 0.93


# ---------- Fixture with a known ranking ----------


def test_ranking_matches_the_hand_derived_order():
    out = ranking()
    baseline = sorted(
        r["name"] for r in out["candidates"] if r["name"].startswith(("Calm LB", "Oldcastle LB"))
    )
    assert len(out["candidates"]) == 13
    assert names(out)[:2] == ["Bargain", "Star"] and names(out)[-1] == "Utility"
    by_name = {r["name"]: r for r in out["candidates"]}
    assert by_name["Bargain"]["score"] == 0.75
    assert by_name["Star"]["score"] == 0.7
    assert by_name["Utility"]["score"] == 0.575
    middle = out["candidates"][2:12]
    assert {r["score"] for r in middle} == {0.675}
    # Tied on score, performance and minutes: player id decides.
    assert [r["player_id"] for r in middle] == sorted(r["player_id"] for r in middle)
    assert baseline  # the baseline LBs are among them
    assert scores(by_name["Star"]) == {
        "position_fit": 1.0, "performance": 1.0, "style": 0.5, "age_fit": 0.666667,
        "value_gap": 0.0,
    }  # fmt: skip
    assert out["incumbent_level"] == 46.2


def test_every_component_reports_its_weight_and_raw_numbers():
    out = ranking()
    star = next(r for r in out["candidates"] if r["name"] == "Star")
    comps = star["components"]
    assert {k: v["weight"] for k, v in comps.items()} == config.TARGET_WEIGHTS
    assert comps["performance"]["raw"]["candidate"] == 96.2
    assert comps["performance"]["raw"]["incumbent_level"] == 46.2
    assert comps["performance"]["raw"]["metrics"]["xa"] == {"per90": 2.0, "percentile": 96.2}
    assert comps["performance"]["raw"]["pool_size"] == 13
    assert comps["age_fit"]["raw"] == {"age": 29, "bounds": (18, 22, 27, 33)}
    assert comps["value_gap"]["raw"]["bargain_log"] == round(-LN2, 6)
    assert comps["position_fit"]["raw"] == {"main_slot": "LB", "other_slots": [], "is_main": True}
    assert comps["style"]["missing"] == "no_successful_player"
    assert by_missing(out, "value_gap") == {"no_valuation"}
    for r in out["candidates"]:
        total = sum(v["weight"] * v["score"] for v in r["components"].values())
        assert r["score"] == round(total / sum(config.TARGET_WEIGHTS.values()), config.DECIMALS)


def by_missing(out, component):
    return {
        r["components"][component]["missing"]
        for r in out["candidates"]
        if r["components"][component]["missing"]
    }


def test_excluded_players_are_counted():
    assert ranking()["excluded"] == {"own_club": 2, "under_270_minutes": 1}


# ---------- Determinism ----------


def test_ranking_is_deterministic():
    first, second = ranking(), ranking()
    assert first == second
    shuffled = target_league()
    random.Random(11).shuffle(shuffled.players)
    assert ranking(shuffled) == first


# ---------- Weights ----------


def test_more_weight_on_performance_puts_star_first(monkeypatch):
    monkeypatch.setitem(config.TARGET_WEIGHTS, "performance", 0.60)
    out = ranking()
    by_name = {r["name"]: r for r in out["candidates"]}
    # Weights now sum to 1.3: Star (.2 + .6 + .1 + .1 + 0)/1.3, Bargain .9/1.3.
    assert names(out)[:2] == ["Star", "Bargain"]
    assert (by_name["Star"]["score"], by_name["Bargain"]["score"]) == (0.769231, 0.692308)
    assert by_name["Star"]["components"]["performance"]["weight"] == 0.60


def test_more_weight_on_value_sinks_star_below_the_baseline(monkeypatch):
    monkeypatch.setitem(config.TARGET_WEIGHTS, "value_gap", 0.40)
    out = ranking()
    # Sum 1.25: Bargain 1.0/1.25 = .8; baseline .8/1.25 = .64; Star and Utility
    # both .7/1.25 = .56, and Star's higher performance breaks the tie.
    assert names(out)[0] == "Bargain"
    assert names(out)[-2:] == ["Star", "Utility"]
    assert {r["score"] for r in out["candidates"][1:11]} == {0.64}


# ---------- Own club ----------


@pytest.mark.parametrize("club", range(1, len(CLUBS) + 1))
def test_no_candidate_from_the_club_itself(club):
    league = target_league()
    for slot in config.SLOTS:
        out = ranking(league, slot, club)
        assert out["candidates"], slot
        assert all(r["club"]["slug"] != CLUBS[club - 1].lower() for r in out["candidates"])
        own = {p.player_id for p in league.players if p.club_id == club}
        assert not own & {r["player_id"] for r in out["candidates"]}


# ---------- Style ----------


def test_style_compares_with_players_the_club_succeeds_with():
    """Thinfold has no successful left-back (46.2 < 60 on LB metrics), so it
    falls back to its defenders, each judged on their own position. Its two
    right-backs, at per-90 2 against ten RBs at 1, score (10 + 2/2)/12 = 91.7
    on RB metrics with 900 of 900 match minutes: successful, but only one
    has a vector (1,1,1,1,0). Its centre-backs score 50 on CB metrics: not
    successful. The
    DEF vectors are Star (1,1,1,1,1, distance 1) and Bargain (0,0,0,0,0,
    distance 2). Similarity: Star (1 + 1/2)/2 = 75, Bargain (0 + 1/2)/2 = 25."""
    league = target_league()
    rbs = sorted(
        p.player_id for p in league.players if p.club_id == THINFOLD and p.main_slot == "RB"
    )
    league.players = [
        replace(p, totals=dict.fromkeys(p.totals, 2.0 * 900 / 90)) if p.player_id in rbs else p
        for p in league.players
    ]
    league.style = {
        rbs[0]: StyleIn("DEF", (1.0, 1.0, 1.0, 1.0, 0.0)),
        9001: StyleIn("DEF", (1.0, 1.0, 1.0, 1.0, 1.0)),
        9002: StyleIn("DEF", (0.0, 0.0, 0.0, 0.0, 0.0)),
    }
    out = ranking(league)
    assert out["successful_players"]["basis"] == "group"
    successful = out["successful_players"]["players"]
    assert [p["player_id"] for p in successful] == [rbs[0]]
    assert (successful[0]["main_slot"], successful[0]["performance"]) == ("RB", 91.7)
    by_name = {r["name"]: r["components"]["style"] for r in out["candidates"]}
    assert by_name["Star"]["score"] == 0.75 and by_name["Bargain"]["score"] == 0.25
    assert by_name["Star"]["raw"]["compared_with"][0] == {
        "player_id": rbs[0], "name": f"Thinfold RB {rbs[0]}", "main_slot": "RB",
        "distance": 1.0, "similarity": 75.0, "pool_size": 2,
    }  # fmt: skip
    assert by_name["Star"]["reason"] == (
        f"Closest in style to Thinfold RB {rbs[0]} (right-back), whom Thinfold does well "
        "with: similarity 75 of 100."
    )
    assert by_name["Utility"]["missing"] == "no_style_vector"


# ---------- Endpoint ----------


def test_endpoint(client, session_factory):
    from datetime import UTC, datetime

    from sqlalchemy import select

    from app.ingest.fpl import load
    from app.models import Player, PlayerPosition, SourceSnapshot
    from tests import fpl_payload as fpl

    with session_factory() as session, session.begin():
        load(session, fpl.bootstrap(), fpl.FIXTURES, fpl.HISTORIES)
        snap = SourceSnapshot(
            source="transfermarkt", dataset="test", version="v1", files={},
            retrieved_at=datetime(2026, 11, 30, tzinfo=UTC),
        )  # fmt: skip
        session.add(snap)
        session.flush()
        ids = {p.display_name: p.id for p in session.scalars(select(Player))}
        for name in ("Striker", "Forward"):
            session.add(
                PlayerPosition(player_id=ids[name], source="transfermarkt",
                               main_position="Centre-Forward", other_positions=[],
                               snapshot_id=snap.id)
            )  # fmt: skip
    r = client.get("/clubs/arsenal/needs/ST/targets", params={"as_of": "2026-12-01"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["slot"] == "ST" and out["config_version"] == config.CONFIG_VERSION
    assert out["excluded"]["own_club"] == 1  # Striker plays for Arsenal
    assert all(c["club"]["slug"] != "arsenal" for c in out["candidates"])
    assert client.get("/clubs/arsenal/needs/XX/targets").status_code == 422
    assert client.get("/clubs/nowhere-fc/needs/ST/targets").status_code == 404


def test_success_is_judged_on_the_players_own_position():
    """Thinfold's defensive midfielders (per-90 1) score (2 + 10/2)/12 = 58.3 on
    DM metrics: not successful, so the DM need falls back to midfielders.
    One Thinfold left winger has xG, xA, goals and assists at 2 per 90 but no
    defensive actions. On winger metrics (xA, xG, goals + assists) against
    eleven wingers at 1 that's (11 + 1/2)/12 = 95.8: successful. On DM metrics
    it would be (3 * 8.3 + 100)/4 = 31.2, so judging on the need's slot would
    have left him out."""
    league = target_league()
    lw = min(p.player_id for p in league.players if p.club_id == THINFOLD and p.main_slot == "LW")
    attacking = {"goals": 20.0, "assists": 20.0, "xg": 20.0, "xa": 20.0}  # 2 per 90 over 900
    league.players = [
        replace(p, totals={**dict.fromkeys(p.totals, 0.0), **attacking}) if p.player_id == lw else p
        for p in league.players
    ]
    league.style = {lw: StyleIn("MID", (1.0,) * 5)}
    out = ranking(league, "DM")
    assert out["successful_players"]["basis"] == "group"
    assert out["successful_players"]["players"] == [
        {"player_id": lw, "name": f"Thinfold LW {lw}", "main_slot": "LW", "performance": 95.8,
         "minutes_at_club": 900},
    ]  # fmt: skip


# ---------- Reasons, contributions, ranking notes ----------


def test_every_component_says_why_it_scored_as_it_did():
    star = next(r for r in ranking()["candidates"] if r["name"] == "Star")
    assert {k: v["reason"] for k, v in star["components"].items()} == {
        "position_fit": "Main position is left-back.",
        "performance": (
            "96th percentile per 90 among league left-back players, against Thinfold's "
            "left-back players at the 46th: +50 points."
        ),
        "style": (
            "Thinfold has no player who meets the style bar (60th percentile in their own "
            "position with half the club's minutes): scored neutral (0.5)."
        ),
        "age_fit": "Age 29: past 27; fit falls to 0 at 33.",
        "value_gap": "Model estimate €5.0m against Transfermarkt €10.0m (7 Oct 2026): 50% below.",
    }
    utility = next(r for r in ranking()["candidates"] if r["name"] == "Utility")
    assert utility["components"]["position_fit"]["reason"] == (
        "Plays left-back as another position (main: centre-back), so fit is 0.5."
    )
    assert utility["components"]["value_gap"]["reason"].startswith("No model estimate")


def test_contributions_add_up_to_the_score():
    for r in ranking()["candidates"]:
        comps = r["components"]
        total = sum(config.TARGET_WEIGHTS.values())
        for v in comps.values():
            assert v["contribution"] == round(v["weight"] * v["score"] / total, config.DECIMALS)
        assert abs(sum(v["contribution"] for v in comps.values()) - r["score"]) < 1e-5


def test_ranking_notes_explain_each_place():
    out = ranking()
    notes = {r["rank"]: r["ranking_note"] for r in out["candidates"]}
    assert notes[1] == "0.050 ahead of #2 Star."
    assert notes[2] == "0.050 behind #1 Bargain."
    assert notes[3] == "0.025 behind #2 Star."
    third, fourth = out["candidates"][2], out["candidates"][3]
    assert notes[4] == (
        f"Level with #3 {third['name']} on score; placed below by player id "
        f"({fourth['player_id']} against {third['player_id']})."
    )
    assert notes[13] == f"0.100 behind #12 {out['candidates'][11]['name']}."
