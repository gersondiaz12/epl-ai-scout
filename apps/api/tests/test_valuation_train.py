"""Training, selection and evaluation of the valuation models.

Most tests use a synthetic feature table (seeded), so the results are exact
and nothing depends on the real data. The DB tests reuse the feature-table
fixture from test_valuation_features.
"""

from dataclasses import replace
from datetime import date
from math import exp, log

import numpy as np
import pytest
from sqlalchemy import func, select

from app.models import ValuationModel, ValuationPrediction
from app.valuation.baselines import Baselines, age_band
from app.valuation.features import FEATURES, FeatureRow, FeatureTable, snapshot_date
from app.valuation.metrics import band, summarize
from app.valuation.predict import score
from app.valuation.train import (
    GRID,
    VARIANTS,
    grid,
    split_seasons,
    store,
    train_variant,
)
from tests.test_valuation_features import db  # noqa: F401 (fixture)

SEASONS = ("2021-22", "2022-23", "2023-24", "2024-25")


def synthetic_tables(seed: int = 0, n: int = 120) -> dict[str, FeatureTable]:
    """Values driven by age, minutes, xG and the previous value, plus noise."""
    rng = np.random.default_rng(seed)
    tables, vid = {}, 0
    for label in SEASONS:
        t = FeatureTable(label, snapshot_date(label))
        for pid in range(1, n + 1):
            age = float(rng.uniform(18, 35))
            pos = ("GK", "DEF", "MID", "FWD")[pid % 4]
            minutes = float(rng.integers(300, 3420))
            xg = float(rng.uniform(0, 0.7)) if pos != "GK" else 0.0
            true = 16 + 1.5 * minutes / 3420 + 1.2 * xg - 0.08 * max(age - 26, 0)
            prev = true + float(rng.normal(0, 0.3))
            target = true + float(rng.normal(0, 0.2))
            f = dict.fromkeys(FEATURES, 0.0)
            f.update(
                age=age,
                **{f"pos_{p.lower()}": float(p == pos) for p in ("GK", "DEF", "MID", "FWD")},
                minutes=minutes,
                minutes_share=minutes / 3420,
                starts=float(minutes // 90),
                xg_p90=xg,
                minutes_prev=float(rng.integers(0, 3420)),
                contract_years_left=None,
                contract_known=0.0,
                log_prev_value=prev if pid % 10 else None,  # some with no previous value
            )
            vid += 2
            t.rows.append(FeatureRow(pid, label, t.snapshot, f, vid, round(exp(target)), vid - 1))
        tables[label] = t
    return tables


@pytest.fixture(scope="module")
def trained():
    tables = synthetic_tables()
    return tables, {v: train_variant(tables, v) for v in VARIANTS}


# ---------- Splits, metrics, baselines ----------


def test_seasons_split_by_time_and_never_overlap():
    s = split_seasons(["2024-25", "2022-23", "2025-26", "2023-24"])
    assert (s.train, s.validate, s.test) == (["2022-23", "2023-24"], ["2024-25"], ["2025-26"])
    assert max(s.train) < min(s.validate) <= max(s.validate) < min(s.test)
    with pytest.raises(ValueError):
        split_seasons(["2023-24", "2024-25"])


def test_grid_is_the_documented_twelve_points():
    assert len(grid()) == 12
    assert set(GRID) == {"max_depth", "eta", "min_child_weight"}


def test_variants_differ_only_by_the_previous_value():
    assert VARIANTS["with_prev"] == FEATURES
    assert set(FEATURES) - set(VARIANTS["no_prev"]) == {"log_prev_value"}


def test_metrics_by_hand():
    # Predictions of 2x and 0.5x the actual value: log errors +log2 and -log2.
    m = summarize([log(10e6), log(10e6)], [log(20e6), log(5e6)])
    assert m["n"] == 2
    assert m["log_rmse"] == pytest.approx(log(2), abs=1e-6)
    assert m["log_mae"] == pytest.approx(log(2), abs=1e-6)
    assert m["bias"] == pytest.approx(0.0, abs=1e-6)
    assert m["mdape"] == pytest.approx(0.75)  # median of 100% and 50%
    assert (band(4.99e6), band(5e6), band(50e6)) == ("<5m", "5-20m", ">50m")


def row(age, pos, value, prev=None):
    f = dict.fromkeys(FEATURES, 0.0)
    f.update({f"pos_{p}": float(p == pos) for p in ("gk", "def", "mid", "fwd")})
    f.update(age=age, log_prev_value=None if prev is None else log(prev))
    return FeatureRow(1, "2022-23", date(2023, 6, 30), f, 1, value, None)


def test_baselines_by_hand():
    rows = [
        row(20, "fwd", 10e6, prev=5e6),
        row(21, "fwd", 40e6, prev=10e6),
        row(29, "def", 8e6, prev=8e6),
    ]
    b = Baselines.fit(rows)
    assert age_band(21.9) == "<=21" and age_band(22.0) == "22-24" and age_band(31) == "31+"
    assert b.b1(row(19, "fwd", 1)) == pytest.approx(log(20e6))  # median of 10m, 40m
    assert b.b1(row(25, "fwd", 1)) == pytest.approx(log(20e6))  # no 25-27 FWD: position
    assert b.b1(row(25, "gk", 1)) == pytest.approx(log(10e6))  # no GK at all: overall
    assert b.b2(row(25, "gk", 1, prev=3e6)) == pytest.approx(log(3e6))
    assert b.b2(row(25, "gk", 1)) == b.b1(row(25, "gk", 1))  # no previous value: B1
    # <=21 growth: median of log 2 and log 4.
    assert b.b3(row(20, "mid", 1, prev=1e6)) == pytest.approx(log(1e6) + log(8) / 2)


# ---------- Training ----------


def test_both_models_beat_their_baselines_on_learnable_data(trained):
    _, results = trained
    for variant, r in results.items():
        assert r.metrics["bar"] == {"no_prev": "B1", "with_prev": "B2"}[variant]
        assert r.metrics["shuffled_target_check"]["passed"]
        assert r.metrics["beats_bar_on_test"] and r.passed
        assert (r.row_counts["train"], r.row_counts["validate"], r.row_counts["test"]) == (
            240, 120, 120
        )  # fmt: skip
        assert len(r.search) == 12
        assert {"model", "B1", "B2", "B3"} <= set(r.metrics["test"])
        assert set(r.metrics["test"]["model"]["by_position"]) == {"GK", "DEF", "MID", "FWD"}


def test_training_twice_gives_the_same_model(trained):
    tables, results = trained
    again = train_variant(tables, "no_prev")
    first = results["no_prev"]
    assert again.data_fingerprint == first.data_fingerprint
    assert again.artifact_sha256 == first.artifact_sha256
    assert again.metrics == first.metrics


def test_the_test_season_never_influences_the_model(trained):
    """Selection uses train and validate only, and the final model is fitted
    on them: changing every test-season target changes only the test scores."""
    tables, results = trained
    test_label = SEASONS[-1]
    poisoned = dict(tables)
    poisoned[test_label] = replace(
        tables[test_label],
        rows=[
            replace(r, target_value_eur=r.target_value_eur * 50) for r in tables[test_label].rows
        ],
    )
    r = train_variant(poisoned, "with_prev")
    first = results["with_prev"]
    assert (r.params, r.search, r.best_iteration) == (
        first.params,
        first.search,
        first.best_iteration,
    )
    assert r.artifact_sha256 == first.artifact_sha256
    assert r.metrics["validate"] == first.metrics["validate"]
    assert r.metrics["test"] != first.metrics["test"]


def test_a_model_that_cant_beat_its_baseline_fails():
    """Pure noise targets: the model has nothing to learn."""
    rng = np.random.default_rng(1)
    tables = synthetic_tables()
    noisy = {
        lab: replace(
            t, rows=[replace(r, target_value_eur=round(exp(16 + rng.normal(0, 1)))) for r in t.rows]
        )
        for lab, t in tables.items()
    }
    r = train_variant(noisy, "with_prev")
    assert not r.passed


# ---------- Storing and scoring ----------


def test_store_is_idempotent_and_activates_only_passing_models(session_factory, trained):
    _, results = trained
    with session_factory() as session, session.begin():
        a = store(session, results["no_prev"], today=date(2026, 11, 30))
        assert a.is_active and a.version.startswith("no_prev-20261130-")
        assert a.features == list(VARIANTS["no_prev"])
        assert (a.train_seasons, a.validate_seasons, a.test_seasons) == (
            ["2021-22", "2022-23"], ["2023-24"], ["2024-25"]
        )  # fmt: skip
        assert a.metrics["test"]["model"]["overall"]["n"] == 120
    with session_factory() as session, session.begin():
        assert store(session, results["no_prev"]).id == a.id
        assert session.scalar(select(func.count()).select_from(ValuationModel)) == 1
        failing = replace(results["with_prev"], passed=False, artifact_sha256="f" * 64)
        assert not store(session, failing).is_active


def test_scoring_writes_the_bargain_signal_once(session_factory, db, trained):  # noqa: F811
    _, results = trained
    with session_factory() as session, session.begin():
        model = store(session, results["with_prev"])
        model.test_seasons = ["2024-25"]  # the fixture's season with targets
        summary = score(session, model)
    # Striker and Keeper have actual values; Forward (current, 1,000 minutes,
    # no post-season value) is scored for the bargain signal only.
    assert (summary["rows"], summary["test"], summary["written"]) == (3, 2, 3)
    with session_factory() as session:
        preds = {
            p.player_id: p for p in session.scalars(select(ValuationPrediction))
        }  # fmt: skip
    striker = preds[db["ids"]["Striker"]]
    assert striker.actual_value_eur == 40_000_000
    assert striker.snapshot_date == date(2025, 6, 30)
    # Bargain against the latest value, whose date is kept beside it.
    assert striker.current_value_eur == 40_000_000
    assert striker.current_valued_on == date(2025, 6, 5)
    assert striker.bargain_eur == striker.predicted_value_eur - 40_000_000
    assert striker.bargain_log == pytest.approx(
        log(striker.predicted_value_eur / 40_000_000), abs=1e-6
    )
    forward = preds[db["ids"]["Forward"]]
    assert forward.split == "inference" and forward.actual_value_id is None
    assert forward.bargain_eur == forward.predicted_value_eur - 9_000_000
    # Mover (200 minutes) is counted, not scored.
    assert summary["skipped"] == {"under_270_minutes": 1}
    assert summary["current_players"] == 4
    # A re-run with unchanged inputs writes nothing.
    with session_factory() as session, session.begin():
        assert score(session, session.get(ValuationModel, model.id))["written"] == 0
