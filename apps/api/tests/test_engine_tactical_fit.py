"""The tactical-fit component and its config flag.

Flag off (the default): every club's every slot ranks exactly as the engine
did before archetypes existed. tests/golden/targets_flag_off.json holds a
SHA-256 of each of the 60 rankings' full output (candidates, scores,
components, weights, raw numbers, reasons, notes) and CONFIG_VERSION,
captured at commit 885dfab before any change (see tests/golden_targets.py).

Flag on, on the style fixture of test_engine_targets
(test_style_compares_with_players_the_club_succeeds_with): Thinfold's one
successful defender is right-back R (900 of 900 minutes), archetype 1. Star
is archetype 1, Bargain archetype 2; nobody else has a vector. Weights
.20/.30/.10/.10/.15/.15 (position, performance, style, tactical, age, value):
- Star: 1, 1, .75, 900/900 = 1, .666667, 0 -> .2 + .3 + .075 + .1 + .1 = 0.775
- Bargain: 1, .5, .25, 0/900 = 0, 1, 1 -> .2 + .15 + .025 + 0 + .15 + .15 = 0.675
- baseline LBs: 1, .5, .5, .5 (no archetype), 1, .5 -> 0.675
- Utility: .5, .5, .5, .5, 1, .5 -> 0.575
"""

import json
from dataclasses import replace

from app.engines import config
from app.engines.inputs import ArchetypeIn, StyleIn
from app.reports.facts import build_facts
from tests.golden_targets import GOLDEN, digests
from tests.test_engine_targets import THINFOLD, ranking, target_league


def test_rankings_are_identical_to_before_when_the_flag_is_off():
    assert config.TACTICAL_FIT_ENABLED is False
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert config.CONFIG_VERSION == golden["config_version"] == config._version()
    now = digests()
    changed = sorted(k for k in golden["rankings"] if now.get(k) != golden["rankings"][k])
    assert set(now) == set(golden["rankings"]) and len(now) == 60
    assert changed == [], f"rankings differ from before for {changed}"


def test_flag_off_has_no_tactical_fit_anywhere():
    out = ranking()
    assert out["weights"] is config.TARGET_WEIGHTS
    assert "archetype_fit_id" not in out["inputs"]
    assert all("tactical_fit" not in r["components"] for r in out["candidates"])


def style_league():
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
    league.archetype_fit_id = 1
    league.archetype_groups = frozenset({"DEF", "MID"})
    league.archetypes = {
        rbs[0]: ArchetypeIn(1, "Box defender", "DEF", 0.5),
        9001: ArchetypeIn(1, "Box defender", "DEF", 0.4),
        9002: ArchetypeIn(2, "Chance creator", "DEF", 0.3),
    }
    return league, rbs[0]


def on(monkeypatch):
    monkeypatch.setattr(config, "TACTICAL_FIT_ENABLED", True)


def test_flag_on_scores_tactical_fit_by_hand(monkeypatch):
    on(monkeypatch)
    league, rb = style_league()
    out = ranking(league)
    by_name = {r["name"]: r for r in out["candidates"]}
    star, bargain = by_name["Star"], by_name["Bargain"]
    assert out["weights"] == config.TACTICAL_FIT_WEIGHTS
    assert out["inputs"]["archetype_fit_id"] == 1
    assert star["components"]["tactical_fit"]["score"] == 1.0
    assert bargain["components"]["tactical_fit"]["score"] == 0.0
    assert (star["score"], bargain["score"], by_name["Utility"]["score"]) == (0.775, 0.675, 0.575)
    assert out["candidates"][0]["name"] == "Star"
    assert {r["score"] for r in out["candidates"][1:12]} == {0.675}
    assert star["components"]["tactical_fit"]["raw"] == {
        "fit_id": 1,
        "candidate": {"lineage_id": 1, "name": "Box defender", "distance": 0.4},
        "club_mix": [{"lineage_id": 1, "name": "Box defender", "minutes": 900, "players": [rb]}],
    }
    assert star["components"]["tactical_fit"]["reason"] == (
        "Plays as Box defender: 900 of the 900 minutes Thinfold gets from the players it does "
        "well with here come from that archetype."
    )
    for r in out["candidates"]:
        comps = r["components"]
        assert {k: v["weight"] for k, v in comps.items()} == config.TACTICAL_FIT_WEIGHTS
        assert abs(sum(v["contribution"] for v in comps.values()) - r["score"]) < 1e-5


def test_missing_archetype_data_scores_neutral_with_a_reason(monkeypatch):
    on(monkeypatch)
    league, _ = style_league()
    by_name = {r["name"]: r["components"]["tactical_fit"] for r in ranking(league)["candidates"]}
    assert (by_name["Utility"]["score"], by_name["Utility"]["missing"]) == (0.5, "no_archetype")
    league.archetype_groups = frozenset({"MID"})  # DEF failed its fit
    league.archetypes = {}
    by_name = {r["name"]: r["components"]["tactical_fit"] for r in ranking(league)["candidates"]}
    assert by_name["Star"]["missing"] == "no_archetypes" and by_name["Star"]["score"] == 0.5
    plain = {r["name"]: r["components"]["tactical_fit"] for r in ranking()["candidates"]}
    assert plain["Star"]["missing"] == "no_successful_player"


def test_no_comparable_archetype_when_the_successful_players_have_none(monkeypatch):
    on(monkeypatch)
    league, rb = style_league()
    del league.archetypes[rb]
    star = next(r for r in ranking(league)["candidates"] if r["name"] == "Star")
    assert star["components"]["tactical_fit"]["missing"] == "no_comparable_archetype"


def test_the_flag_changes_the_config_version_only_when_on(monkeypatch):
    off = config._version()
    on(monkeypatch)
    assert config._version() != off
    monkeypatch.setitem(config.TACTICAL_FIT_WEIGHTS, "tactical_fit", 0.2)
    assert len({off, config._version()}) == 2


def test_tactical_fit_weights_sum_to_one_and_keep_the_other_weights():
    w = config.TACTICAL_FIT_WEIGHTS
    assert round(sum(w.values()), 9) == 1.0
    assert w["style"] + w["tactical_fit"] == config.TARGET_WEIGHTS["style"]
    assert {k: v for k, v in w.items() if k not in ("style", "tactical_fit")} == {
        k: v for k, v in config.TARGET_WEIGHTS.items() if k != "style"
    }


def test_report_facts_carry_tactical_fit_only_when_it_exists(monkeypatch):
    out = ranking()
    star = next(r for r in out["candidates"] if r["name"] == "Star")
    assert not [k for k in build_facts(out, star["player_id"])["values"] if "tactical_fit" in k]
    on(monkeypatch)
    league, _ = style_league()
    out = ranking(league)
    star = next(r for r in out["candidates"] if r["name"] == "Star")
    facts = build_facts(out, star["player_id"])
    assert facts["archetype_fit_id"] == 1
    facts = facts["values"]
    assert facts["components.tactical_fit.score"] == 1.0
    assert facts["components.tactical_fit.archetype"] == "Box defender"
