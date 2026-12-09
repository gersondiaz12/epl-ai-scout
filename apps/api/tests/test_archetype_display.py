"""Archetypes shown to scouts: the player profile's style data and the ranked
targets carry each player's archetype in the active fit, from the same
assignment the engine uses, with a reason when there is none. Display only:
the ranking itself is unchanged (test_engine_tactical_fit checks that)."""

from datetime import UTC, datetime

from sqlalchemy import select

from app.engines.inputs import League, StyleIn, read_archetypes
from app.models import Position, StyleArchetype, StyleArchetypeFit, StyleVectorVersion
from app.routers.clubs import target_archetypes
from app.similarity.archetype_store import assign
from tests.test_operator_archetypes import ZERO, make_fit
from tests.test_similarity import league, run_build  # noqa: F401 (league is a fixture)


def by_hand_league() -> League:
    out = League(season="2026-27", clubs={})
    out.style = {
        10: StyleIn("DEF", (0.8, 0, 0, 0, 0)),
        11: StyleIn("DEF", (-0.5, 0, 0, 0, 0)),
        12: StyleIn("FWD", (0.0, 0, 0, 0, 0)),  # FWD failed the fit
    }
    return out


def test_display_and_engine_use_the_same_assignment(session_factory):
    make_fit(session_factory)
    lg = by_hand_league()
    with session_factory() as s:
        read_archetypes(s, lg)
        found = assign(s, ((p, v.group, v.embedding) for p, v in lg.style.items()))
    assert found.fit_id == lg.archetype_fit_id and found.groups == lg.archetype_groups
    assert {p: (a.lineage_id, a.name, a.group, a.distance) for p, a in found.players.items()} == {
        p: (a.lineage_id, a.name, a.group, a.distance) for p, a in lg.archetypes.items()
    }
    assert {a.of for a in found.players.values()} == {2}  # two DEF archetypes in use


def test_targets_carry_each_candidates_archetype_or_why_not(session_factory):
    lg = by_hand_league()
    with session_factory() as s:
        none = target_archetypes(s, lg, [10, 11, 12, 13])
    assert none.fit_id is None and none.players == {} and none.missing == {}
    fit_id = make_fit(session_factory)
    with session_factory() as s:
        out = target_archetypes(s, lg, [10, 11, 12, 13])
    assert out.fit_id == fit_id
    assert {p: (a.lineage_id, a.name, a.distance) for p, a in out.players.items()} == {
        10: (1, "Goal threat", 0.2),
        11: (2, "Low shot volume", 0.5),
    }
    assert out.missing == {12: "no_archetypes", 13: "no_style_vector"}


def add_def_fit(session_factory) -> int:
    """An active fit on the current build: DEF split into a box defender (CBI
    +1) and a chance creator (xA +1); FWD stored but not in use."""
    with session_factory() as s, s.begin():
        build = s.scalar(select(StyleVectorVersion).where(StyleVectorVersion.is_current))
        fit = StyleArchetypeFit(
            fitted_at=datetime.now(UTC), vector_version_id=build.id, settings={},
            metrics={}, passed=True, is_active=True, fingerprint="display",
        )  # fmt: skip
        s.add(fit)
        s.flush()
        for pos, ordinal, lineage, z, name, in_use in (
            ("DEF", 1, 1, {"cbi": 1.0}, "Box defender", True),
            ("DEF", 2, 2, {"xa": 1.0}, "Chance creator", True),
            ("FWD", 1, 3, {}, "Balanced", False),
        ):
            s.add(
                StyleArchetype(
                    fit_id=fit.id, position=Position(pos), ordinal=ordinal, lineage_id=lineage,
                    centroid_z={**ZERO, **z}, centroid_per90=ZERO, size=10,
                    default_name=name, distinctive=[], in_use=in_use,
                )
            )  # fmt: skip
        return fit.id


def archetype(client, pid):
    out = client.get(f"/players/{pid}/similar").json()
    return out["archetype"], out["archetype_missing"]


def test_profile_style_data_carries_the_archetype(client, session_factory, league):  # noqa: F811
    run_build(session_factory)
    assert archetype(client, league["Stopper"]) == (None, "no_active_fit")
    fit_id = add_def_fit(session_factory)
    stopper, missing = archetype(client, league["Stopper"])
    assert missing is None
    assert (stopper["fit_id"], stopper["lineage_id"], stopper["name"]) == (
        fit_id,
        1,
        "Box defender",
    )
    assert stopper["group"] == "DEF" and stopper["of"] == 2 and stopper["distance"] >= 0
    assert archetype(client, league["Overlap"])[0]["name"] == "Chance creator"
    assert archetype(client, league["Striker"]) == (None, "no_archetypes")
    assert archetype(client, league["Keeper"]) == (None, "no_style_vector")
    assert archetype(client, league["Rookie"]) == (None, "no_style_vector")
