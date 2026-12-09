"""Archetype storage and the operator endpoints: only a passing fit can be
active, renames are append-only and validated on the server, and the engine
loader assigns each vector to its nearest in-use archetype with the current
name. Role checks for every /operator route are in test_auth."""

from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError

from app.engines.inputs import League, StyleIn, read_archetypes
from app.models import Position, StyleArchetype, StyleArchetypeFit, StyleVectorVersion
from tests.test_auth import api, bearer, token  # noqa: F401 (api is a fixture)

OP = bearer(token(sub="op-1", role="operator"))
ZERO = {"xg": 0.0, "xa": 0.0, "tackles": 0.0, "cbi": 0.0, "recoveries": 0.0}


def make_fit(session_factory, *, passed=True, active=True, fp="fp1"):
    """A fit with two in-use DEF archetypes (xG +1 and -1) and one FWD
    archetype whose group failed (not in use)."""
    with session_factory() as s, s.begin():
        build = StyleVectorVersion(
            built_at=datetime.now(UTC), is_current=True, builder_version="1",
            window_seasons=[], metrics=[], weights={}, clip=3.0, min_minutes=900,
            reference={}, input_fingerprint=fp, counts={},
        )  # fmt: skip
        s.add(build)
        s.flush()
        fit = StyleArchetypeFit(
            fitted_at=datetime.now(UTC), vector_version_id=build.id, settings={},
            metrics={}, passed=passed, is_active=active, fingerprint=fp,
        )  # fmt: skip
        s.add(fit)
        s.flush()
        for pos, ordinal, lineage, xg, name, in_use in (
            ("DEF", 1, 1, 1.0, "Goal threat", True),
            ("DEF", 2, 2, -1.0, "Low shot volume", True),
            ("FWD", 1, 3, 0.0, "Balanced", False),
        ):
            s.add(
                StyleArchetype(
                    fit_id=fit.id, position=Position(pos), ordinal=ordinal, lineage_id=lineage,
                    centroid_z={**ZERO, "xg": xg}, centroid_per90=ZERO, size=10,
                    default_name=name, distinctive=[], in_use=in_use,
                )
            )  # fmt: skip
        return fit.id


def test_only_a_passing_fit_can_be_active(session_factory):
    with pytest.raises(IntegrityError):
        make_fit(session_factory, passed=False, active=True)


def test_list_before_any_fit_is_empty(api):  # noqa: F811
    assert api.get("/operator/archetypes", headers=OP).json() == {"fit": None, "archetypes": []}


def test_list_and_rename(api, session_factory):  # noqa: F811
    fit_id = make_fit(session_factory)
    body = api.get("/operator/archetypes", headers=OP).json()
    assert body["fit"]["id"] == fit_id and body["fit"]["is_active"] is True
    assert [(x["position"], x["name"], x["in_use"]) for x in body["archetypes"]] == [
        ("DEF", "Goal threat", True),
        ("DEF", "Low shot volume", True),
        ("FWD", "Balanced", False),
    ]
    post = api.post(
        "/operator/archetypes/1/names", headers=OP,
        json={"name": " Attacking full-back ", "reason": "reads better for scouts"},
    )  # fmt: skip
    assert post.status_code == 200, post.text
    assert post.json()["name"] == "Attacking full-back"
    assert post.json()["decided_by"] == "operator:op-1"
    api.post("/operator/archetypes/1/names", headers=OP, json={"name": "Overlapper", "reason": "x"})
    first = api.get("/operator/archetypes", headers=OP).json()["archetypes"][0]
    assert first["name"] == "Overlapper" and first["default_name"] == "Goal threat"
    assert [n["name"] for n in first["names"]] == ["Overlapper", "Attacking full-back"]


@pytest.mark.parametrize(
    "body",
    [
        {"name": "x", "reason": "   "},
        {"name": "   ", "reason": "x"},
        {"name": "x" * 41, "reason": "x"},
        {"name": "x"},
        {"name": "x", "reason": "x", "decided_by": "someone"},
    ],
)
def test_rename_is_validated_on_the_server(api, session_factory, body):  # noqa: F811
    make_fit(session_factory)
    assert api.post("/operator/archetypes/1/names", headers=OP, json=body).status_code == 422


def test_rename_an_unknown_archetype(api, session_factory):  # noqa: F811
    make_fit(session_factory)
    r = api.post("/operator/archetypes/99/names", headers=OP, json={"name": "x", "reason": "x"})
    assert r.status_code == 404


def test_loader_assigns_the_nearest_in_use_archetype_with_its_current_name(
    api,  # noqa: F811
    session_factory,
):
    fit_id = make_fit(session_factory)
    api.post("/operator/archetypes/2/names", headers=OP, json={"name": "Stopper", "reason": "x"})
    league = League(season="2026-27", clubs={})
    league.style = {
        10: StyleIn("DEF", (0.8, 0, 0, 0, 0)),
        11: StyleIn("DEF", (-0.5, 0, 0, 0, 0)),
        12: StyleIn("FWD", (0.0, 0, 0, 0, 0)),  # FWD failed: no archetype
    }
    with session_factory() as s:
        read_archetypes(s, league)
    assert league.archetype_fit_id == fit_id
    assert league.archetype_groups == frozenset({"DEF"})
    assert {pid: (x.lineage_id, x.name, x.distance) for pid, x in league.archetypes.items()} == {
        10: (1, "Goal threat", 0.2),
        11: (2, "Stopper", 0.5),
    }
