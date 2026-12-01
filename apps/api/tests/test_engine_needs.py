"""Squad needs engine: formulas, hand-built fixture squads with known answers,
invariants, and the endpoint.

The fixture league has six clubs. Each club gets the same healthy baseline
squad: in every slot, REQUIRED_DEPTH players aged 25, 900 minutes each,
contracts to 2030, identical per-90s. Four clubs then get one weakness each.
With as_of 2026-12-01 and the config weights (depth .25, age .15,
concentration .15, contract .15, incumbent .30), the answers are:

- a baseline slot: depth 0, age 0, contract 0; concentration 0.5 (every club
  has the same top share: percentile (0 + 6/2) / 6); incumbent 0.5 (identical
  per-90s: 50th percentile). Score .15*.5 + .30*.5 = 0.225, severity "none".
- Thinfold LB: one left-back, aged 33, 900 minutes, contract to 2027-06-30.
  depth (2-1)/2 = 0.5; age 1.0; concentration: top share 1.0 vs five clubs at
  0.5 -> (5 + 0.5)/6 = 0.916667; contract 1.0; incumbent 0.5.
  Score .125 + .15 + .1375 + .15 + .15 = 0.7125, "high".
- Oldcastle CB: four CBs with 800, 700, 150, 150 minutes; the 800 and 700 are
  aged 33 and 32. age 1500/1800 = 0.833333; concentration 800/1800 = .444 vs
  five at .25 -> 0.916667; incumbent 0.5 (only the two 270+ players are
  measured, both at the 50th). Score .125 + .1375 + .15 = 0.4125, "low".
- Onemanband ST: two strikers with 890 and 10 minutes; the 890 one's contract
  ends 2027-05-31. depth 0 (both have minutes); concentration .989 vs five at
  .5 -> 0.916667; contract 890/900 = 0.988889; incumbent 0.5.
  Score .1375 + .148333 + .15 = 0.435833, "low".
- Weakside DM: both defensive midfielders have 0 on every DM per-90 while
  the other ten DMs have 1. Their percentile: (0 + 2/2)/12 = 8.3 ->
  incumbent 1 - .083 = 0.917. Score .075 + .2751 = 0.3501, "low".
- Goalkeepers: concentration isn't scored (weight 0), so a baseline GK slot
  is .30*.5 / .85 = 0.176471.
- Steady and Calm: no weakness. Their best need is a 0.225 tie between RB,
  CM, AM, LW and RW (CB, LB, DM and ST sit lower because of the weak clubs),
  broken by slot order, so RB is first, and every severity is "none".
"""

import random
from dataclasses import replace
from datetime import date

import pytest
from sqlalchemy import select

from app.engines import components as c
from app.engines import config
from app.engines.config import NEED_WEIGHTS, REQUIRED_DEPTH, SLOT_METRICS, SLOTS
from app.engines.inputs import TOTALS, League, PlayerIn
from app.engines.needs import club_needs

AS_OF = date(2026, 12, 1)
AGE_25 = date(2001, 1, 1)
CLUBS = ["Thinfold", "Oldcastle", "Onemanband", "Weakside", "Steady", "Calm"]
GROUP = {"GK": "GK", "CB": "DEF", "LB": "DEF", "RB": "DEF", "ST": "FWD"}


def make(pid, club, slot, minutes, *, born=AGE_25, contract=date(2030, 6, 30), level=1.0,
         others=()):  # fmt: skip
    """A player whose every per-90 equals `level`."""
    totals = dict.fromkeys(TOTALS, level * minutes / 90)
    return PlayerIn(
        player_id=pid, name=f"{club} {slot} {pid}", club_id=CLUBS.index(club) + 1,
        group=GROUP.get(slot, "MID"), birth_date=born, main_slot=slot, other_slots=tuple(others),
        season_minutes=minutes, minutes_at_club=minutes, totals=totals, contract_expires=contract,
    )  # fmt: skip


def fixture_league() -> League:
    ids = iter(range(1, 10_000))
    special = {
        ("Thinfold", "LB"): [dict(minutes=900, born=date(1993, 1, 1), contract=date(2027, 6, 30))],
        ("Oldcastle", "CB"): [
            dict(minutes=800, born=date(1993, 1, 1)),
            dict(minutes=700, born=date(1994, 1, 1)),
            dict(minutes=150),
            dict(minutes=150),
        ],
        ("Onemanband", "ST"): [dict(minutes=890, contract=date(2027, 5, 31)), dict(minutes=10)],
        ("Weakside", "DM"): [dict(minutes=900, level=0.0), dict(minutes=900, level=0.0)],
    }
    league = League(season="2026-27", clubs={i + 1: (n.lower(), n) for i, n in enumerate(CLUBS)})
    for club in CLUBS:
        for slot in SLOTS:
            specs = special.get((club, slot)) or [dict(minutes=900)] * REQUIRED_DEPTH[slot]
            for spec in specs:
                league.players.append(make(next(ids), club, slot, **spec))
    return league


def needs_of(club, league=None):
    return club_needs(league or fixture_league(), CLUBS.index(club) + 1, AS_OF)


def by_slot(out):
    return {n["slot"]: n for n in out["needs"]}


def scores(need):
    return {k: v["score"] for k, v in need["components"].items()}


# ---------- Formulas ----------


def test_formulas_by_hand():
    assert c.depth(1, 2) == 0.5 and c.depth(2.5, 2) == 0.0 and c.depth(0, 4) == 1.0
    assert c.share(1500, 1800) == 0.833333
    # Percentile among every club's top share; ties count half.
    assert c.concentration(1.0, [1.0, 0.5, 0.5, 0.5]) == 0.875
    assert c.concentration(0.5, [0.5, 0.5]) == 0.5
    assert c.incumbent_quality(38) == 0.62 and c.incumbent_quality(100) == 0.0
    assert c.combine({"a": 1.0, "b": 0.0}, {"a": 0.25, "b": 0.75}) == 0.25
    # A component not scored for the slot (None, weight 0) is left out.
    assert c.combine({"a": 1.0, "b": None}, {"a": 0.25, "b": 0.0}) == 1.0
    assert [c.severity(x) for x in (0.6, 0.5999, 0.45, 0.3, 0.2999)] == [
        "high", "medium", "medium", "low", "none",
    ]  # fmt: skip


def test_weights_sum_to_one_and_cover_every_component():
    assert sum(NEED_WEIGHTS.values()) == pytest.approx(1.0)
    assert set(NEED_WEIGHTS) == {"depth", "age", "concentration", "contract", "incumbent_quality"}
    assert set(SLOT_METRICS) == set(SLOTS) == set(REQUIRED_DEPTH)


# ---------- Fixture squads with known answers ----------


def test_thinfold_needs_a_left_back():
    out = needs_of("Thinfold")
    lb = out["needs"][0]
    assert (lb["slot"], lb["rank"], lb["score"], lb["severity"]) == ("LB", 1, 0.7125, "high")
    assert scores(lb) == {
        "depth": 0.5, "age": 1.0, "concentration": 0.916667, "contract": 1.0,
        "incumbent_quality": 0.5,
    }  # fmt: skip
    raw = {k: v["raw"] for k, v in lb["components"].items()}
    assert (raw["depth"]["cover"], raw["depth"]["required"]) == (1.0, 2)
    assert (raw["age"]["count_old"], raw["age"]["part"], raw["age"]["of"]) == (1, 900, 900)
    assert raw["concentration"]["top_share"] == 1.0
    assert raw["concentration"]["other_clubs_less_concentrated"] == 5
    assert raw["contract"]["players"][0]["expires_on"] == date(2027, 6, 30)
    name = "Thinfold LB "
    assert lb["findings"][0].startswith("1 of 1 left-back players is 31+ (" + name)
    assert any(f.startswith("1 player covers left-back, 2 needed") for f in lb["findings"])
    assert any(
        f.startswith("100% of left-back minutes held by one player")
        and f.endswith("more concentrated than at 5 of the 5 other clubs")
        for f in lb["findings"]
    )
    assert any("(30 Jun 2027), 100% of left-back minutes" in f for f in lb["findings"])


def test_oldcastle_needs_a_centre_back():
    cb = needs_of("Oldcastle")["needs"][0]
    assert (cb["slot"], cb["score"], cb["severity"]) == ("CB", 0.4125, "low")
    assert scores(cb) == {
        "depth": 0.0, "age": 0.833333, "concentration": 0.916667, "contract": 0.0,
        "incumbent_quality": 0.5,
    }  # fmt: skip
    age = cb["components"]["age"]["raw"]
    assert (age["count_old"], age["slot_players"], age["part"], age["of"]) == (2, 4, 1500, 1800)
    assert sorted(p["age"] for p in age["players"]) == [32, 33]
    # Findings run by contribution: incumbent .15, concentration .1375, age .125.
    assert cb["findings"][2].startswith("2 of 4 centre-back players are 31+")
    assert cb["findings"][2].endswith("holding 83% of centre-back minutes")
    # Only the two players with 270+ minutes are measured.
    assert len(cb["components"]["incumbent_quality"]["raw"]["players"]) == 2


def test_onemanband_depends_on_one_striker():
    st = needs_of("Onemanband")["needs"][0]
    assert (st["slot"], st["score"], st["severity"]) == ("ST", 0.435833, "low")
    assert scores(st) == {
        "depth": 0.0, "age": 0.0, "concentration": 0.916667, "contract": 0.988889,
        "incumbent_quality": 0.5,
    }  # fmt: skip
    assert st["components"]["concentration"]["raw"]["top_share"] == 0.9889
    assert "99% of striker minutes held by one player" in " ".join(st["findings"])


def test_weakside_has_weak_defensive_midfielders():
    dm = needs_of("Weakside")["needs"][0]
    assert (dm["slot"], dm["score"], dm["severity"]) == ("DM", 0.3501, "low")
    inc = dm["components"]["incumbent_quality"]
    assert (inc["score"], inc["raw"]["incumbent_level"], inc["raw"]["pool_size"]) == (
        0.917, 8.3, 12,
    )  # fmt: skip
    assert dm["findings"][0].startswith("Incumbents average the 8th percentile")


@pytest.mark.parametrize("club", ["Steady", "Calm"])
def test_healthy_clubs_have_no_need(club):
    out = needs_of(club)
    assert {n["severity"] for n in out["needs"]} == {"none"}
    top = out["needs"][0]
    # Baseline slots tie at 0.225; slot order breaks the tie.
    assert (top["slot"], top["score"]) == ("RB", 0.225)
    assert by_slot(out)["GK"]["score"] == 0.176471
    assert [n["rank"] for n in out["needs"]] == list(range(1, 11))


# ---------- Missing data ----------


def test_missing_data_scores_neutral_and_says_why():
    league = fixture_league()
    lbs = [p for p in league.players if p.club_id == 1 and p.main_slot == "LB"]
    league.players = [
        replace(p, birth_date=None, contract_expires=None, season_minutes=200, minutes_at_club=200)
        if p in lbs
        else p
        for p in league.players
    ]
    lb = by_slot(needs_of("Thinfold", league))["LB"]["components"]
    assert (lb["age"]["score"], lb["age"]["missing"]) == (0.5, "no_known_ages")
    assert (lb["contract"]["score"], lb["contract"]["missing"]) == (0.5, "no_known_contracts")
    inc = lb["incumbent_quality"]
    assert (inc["score"], inc["missing"]) == (0.5, "no_measured_incumbent")
    assert inc["finding"] == "No left-back player has 270+ league minutes to measure"


def test_an_empty_slot_is_a_full_need():
    league = fixture_league()
    league.players = [p for p in league.players if not (p.club_id == 1 and p.main_slot == "LB")]
    lb = by_slot(needs_of("Thinfold", league))["LB"]
    assert scores(lb) == {
        "depth": 1.0, "age": 0.0, "concentration": 1.0, "contract": 0.0,
        "incumbent_quality": 0.5,
    }  # fmt: skip
    assert "No league minutes at left-back this season" in lb["findings"]


def test_other_positions_count_as_half_cover():
    league = fixture_league()
    cover = make(99_999, "Thinfold", "CB", 900, others=("LB",))
    league.players.append(cover)
    lb = by_slot(needs_of("Thinfold", league))["LB"]["components"]["depth"]
    assert (lb["score"], lb["raw"]["cover"]) == (0.25, 1.5)
    assert "(also plays left-back)" in lb["finding"]


# ---------- Invariants ----------


def test_every_score_is_the_weighted_mean_of_its_components():
    for club in CLUBS:
        for need in needs_of(club)["needs"]:
            comps = need["components"]
            scored = {k: v for k, v in comps.items() if v["score"] is not None}
            assert all(0 <= v["score"] <= 1 for v in scored.values())
            expected = dict(NEED_WEIGHTS)
            if need["slot"] == "GK":
                expected["concentration"] = 0.0
            assert {k: v["weight"] for k, v in comps.items()} == expected
            total = sum(v["weight"] * v["score"] for v in scored.values())
            weight = sum(v["weight"] for v in scored.values())
            assert need["score"] == round(total / weight, config.DECIMALS)


# ---------- Goalkeepers ----------


def test_goalkeeper_depth_counts_keepers_without_minutes():
    league = fixture_league()
    keepers = [p for p in league.players if p.club_id == 1 and p.main_slot == "GK"]
    backup = keepers[1]
    league.players = [
        replace(p, season_minutes=0, minutes_at_club=0) if p is backup else p
        for p in league.players
    ]
    depth = by_slot(needs_of("Thinfold", league))["GK"]["components"]["depth"]
    assert (depth["score"], depth["raw"]["cover"]) == (0.0, 2.0)
    assert depth["raw"]["slot_players_without_minutes"] == 1
    assert depth["finding"].endswith("(1 without league minutes this season)")
    # Other slots still count only players with minutes.
    league.players = [
        replace(p, season_minutes=0, minutes_at_club=0)
        if p.club_id == 1
        and p.main_slot == "RB"
        and p.player_id
        == min(q.player_id for q in league.players if q.club_id == 1 and q.main_slot == "RB")
        else p
        for p in league.players
    ]
    rb = by_slot(needs_of("Thinfold", league))["RB"]["components"]["depth"]
    assert (rb["score"], rb["raw"]["cover"]) == (0.5, 1.0)


def test_goalkeeper_concentration_is_not_scored():
    gk = by_slot(needs_of("Steady"))["GK"]
    conc = gk["components"]["concentration"]
    assert (conc["score"], conc["weight"]) == (None, 0.0)
    assert conc["finding"].startswith("Not scored for goalkeeper: one plays every minute")
    assert gk["score"] == 0.176471  # .30 * .5 / (.25 + .15 + .15 + .30)


def test_input_order_never_changes_the_output():
    league = fixture_league()
    expected = needs_of("Oldcastle", league)
    shuffled = fixture_league()
    random.Random(7).shuffle(shuffled.players)
    assert needs_of("Oldcastle", shuffled) == expected


def test_config_version_follows_the_config(monkeypatch):
    before = config._version()
    monkeypatch.setitem(config.NEED_WEIGHTS, "depth", 0.26)
    assert config._version() != before


# ---------- Endpoint ----------


def test_endpoint(client, session_factory):
    from datetime import UTC, datetime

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
        for name, main in (("Striker", "Centre-Forward"), ("Mover", "Centre-Back")):
            session.add(
                PlayerPosition(player_id=ids[name], source="transfermarkt", main_position=main,
                               other_positions=[], snapshot_id=snap.id)
            )  # fmt: skip
    r = client.get("/clubs/arsenal/needs", params={"as_of": "2026-12-01"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["as_of"] == "2026-12-01" and out["config_version"] == config.CONFIG_VERSION
    assert out["inputs"]["positions_captured_on"] == "2026-11-30"
    assert [n["rank"] for n in out["needs"]] == list(range(1, 11))
    st = next(n for n in out["needs"] if n["slot"] == "ST")
    assert st["components"]["depth"]["raw"]["players"][0]["name"].startswith("Striker")
    assert client.get("/clubs/nowhere-fc/needs").status_code == 404


def test_goalkeeper_age_risk_starts_at_34():
    league = fixture_league()
    keepers = [p for p in league.players if p.club_id == 1 and p.main_slot == "GK"]
    ages = {keepers[0].player_id: date(1993, 1, 1), keepers[1].player_id: date(1992, 1, 1)}
    league.players = [
        replace(p, birth_date=ages[p.player_id]) if p.player_id in ages else p
        for p in league.players
    ]
    age = by_slot(needs_of("Thinfold", league))["GK"]["components"]["age"]
    # 33 isn't old for a keeper; 34 is. Each plays 900 of the 1,800 minutes.
    assert (age["score"], age["raw"]["old_age"], age["raw"]["count_old"]) == (0.5, 34, 1)
    assert age["finding"].startswith("1 of 2 goalkeeper players is 34+")
    # Outfield slots keep 31.
    assert by_slot(needs_of("Oldcastle"))["CB"]["components"]["age"]["raw"]["old_age"] == 31
