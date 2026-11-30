"""Train, select and evaluate the market-value models; store them and their
bargain signals.

    uv run python -m app.valuation.train

Seasons split by time, never at random: the last completed feature season is
the test season, the one before it validates, and the rest train (today
2022-23 and 2023-24 / 2024-25 / 2025-26).

1. Each variant (no_prev, with_prev) runs the fixed 12-point grid on train,
   with early stopping on validate, and takes the lowest validate log-RMSE.
   Nothing else is tuned.
2. A shuffled-target model with the chosen settings must not beat B1 on
   validate; if it does, something leaks and the model can't be activated.
3. The chosen settings are refit on train + validate with the chosen number
   of trees, and that model is scored on the test season once. Baselines for
   each step are fitted on the same seasons the model saw.
4. Pass: on test, no_prev beats B1 and with_prev beats B2 on both log-RMSE
   and MdAPE. Only a passing model becomes active. A failing one is stored
   with its metrics and reported as failing; there is no extra tuning.
"""

import hashlib
import json
import logging
import platform
import subprocess
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from itertools import product
from pathlib import Path

import numpy as np
import xgboost as xgb
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.metrics import PER90_MIN_MINUTES
from app.models import ValuationModel
from app.valuation.baselines import Baselines, position, target_log
from app.valuation.features import (
    FEATURES,
    FIRST_FEATURE_SEASON,
    TARGET_WINDOW,
    FeatureRow,
    FeatureTable,
    build,
    completed_seasons,
    missing_shares,
)
from app.valuation.metrics import report
from app.valuation.predict import features_matrix, score

log_ = logging.getLogger("valuation.train")

SEED = 0
MAX_TREES = 2000
PATIENCE = 50
GRID = {"max_depth": (3, 4, 5), "eta": (0.05, 0.1), "min_child_weight": (1, 5)}
FIXED = {
    "objective": "reg:squarederror",
    "tree_method": "hist",
    "subsample": 0.8,
    "colsample_bytree": 0.8,
    "seed": SEED,
    "nthread": 1,
}
VARIANTS = {
    "no_prev": tuple(f for f in FEATURES if f != "log_prev_value"),
    "with_prev": FEATURES,
}
BAR = {"no_prev": "B1", "with_prev": "B2"}  # the baseline each variant must beat
BASELINES = ("B1", "B2", "B3")


@dataclass
class Splits:
    train: list[str]
    validate: list[str]
    test: list[str]


def split_seasons(seasons: list[str]) -> Splits:
    """Last season tests, the one before validates, the rest train."""
    seasons = sorted(seasons)
    if len(seasons) < 3:
        raise ValueError(f"need at least 3 feature seasons, have {seasons}")
    return Splits(seasons[:-2], [seasons[-2]], [seasons[-1]])


def rows_of(tables: dict[str, FeatureTable], labels: list[str]) -> list[FeatureRow]:
    rows = [r for lab in labels for r in sorted(tables[lab].rows, key=lambda r: r.player_id)]
    for r in rows:
        if r.target_value_id is None or r.target_value_id == r.prev_value_id:
            raise ValueError(f"row {r.player_id} {r.season}: target missing or equal to prev")
    return rows


def matrix(rows: list[FeatureRow], features: tuple[str, ...]) -> tuple[np.ndarray, np.ndarray]:
    """Missing stays missing (NaN), never 0."""
    x = features_matrix(rows, features)
    y = np.array([target_log(r) for r in rows], dtype=np.float64)
    return x, y


def dmatrix(x: np.ndarray, y: np.ndarray | None, features: tuple[str, ...]) -> xgb.DMatrix:
    return xgb.DMatrix(x, label=y, feature_names=list(features), missing=np.nan)


def grid() -> list[dict]:
    keys = list(GRID)
    return [dict(zip(keys, values, strict=True)) for values in product(*GRID.values())]


def fit(x, y, features, params: dict, *, rounds: int, val: tuple | None = None) -> xgb.Booster:
    evals = [(dmatrix(*val, features), "validate")] if val else []
    return xgb.train(
        {**FIXED, **params},
        dmatrix(x, y, features),
        num_boost_round=rounds,
        evals=evals,
        early_stopping_rounds=PATIENCE if val else None,
        verbose_eval=False,
    )


def predict(booster: xgb.Booster, x: np.ndarray, features: tuple[str, ...]) -> list[float]:
    return [float(p) for p in booster.predict(dmatrix(x, None, features))]


def fingerprint(features: tuple[str, ...], parts: list[tuple[list[FeatureRow], np.ndarray]]):
    """SHA-256 of the feature list, the row identities and the exact matrices."""
    h = hashlib.sha256(json.dumps(list(features)).encode())
    for rows, x in parts:
        h.update(json.dumps([[r.player_id, r.season, r.target_value_id] for r in rows]).encode())
        h.update(np.ascontiguousarray(x).tobytes())
        h.update(np.array([target_log(r) for r in rows], dtype=np.float64).tobytes())
    return h.hexdigest()


def beats(model: dict, baseline: dict) -> bool:
    return model["log_rmse"] < baseline["log_rmse"] and model["mdape"] < baseline["mdape"]


@dataclass
class TrainResult:
    variant: str
    features: tuple[str, ...]
    splits: Splits
    params: dict
    search: list[dict]
    best_iteration: int
    metrics: dict
    row_counts: dict
    passed: bool
    data_fingerprint: str
    artifact: bytes
    artifact_sha256: str
    booster: xgb.Booster = field(repr=False)


def evaluate(rows, predicted, baselines: Baselines) -> dict:
    actual = [target_log(r) for r in rows]
    positions = [position(r) for r in rows]
    out = {"model": report(positions, actual, predicted)}
    for name in BASELINES:
        out[name] = report(positions, actual, baselines.predict(name, rows))
    return out


def train_variant(tables: dict[str, FeatureTable], variant: str) -> TrainResult:
    features = VARIANTS[variant]
    splits = split_seasons(list(tables))
    train_rows = rows_of(tables, splits.train)
    val_rows = rows_of(tables, splits.validate)
    test_rows = rows_of(tables, splits.test)
    x_tr, y_tr = matrix(train_rows, features)
    x_va, y_va = matrix(val_rows, features)
    x_te, _ = matrix(test_rows, features)

    # 1. Grid on train, early stopping and choice on validate.
    search = []
    for params in grid():
        b = fit(x_tr, y_tr, features, params, rounds=MAX_TREES, val=(x_va, y_va))
        pred = b.predict(dmatrix(x_va, None, features), iteration_range=(0, b.best_iteration + 1))
        rmse = float(np.sqrt(np.mean((pred.astype(np.float64) - y_va) ** 2)))
        search.append({**params, "best_iteration": b.best_iteration, "validate_log_rmse": rmse})
    best = min(search, key=lambda s: s["validate_log_rmse"])  # ties: first in grid order
    params = {k: best[k] for k in GRID}
    best_iteration = best["best_iteration"]
    chosen = fit(x_tr, y_tr, features, params, rounds=best_iteration + 1)
    base_train = Baselines.fit(train_rows)
    validate = evaluate(val_rows, predict(chosen, x_va, features), base_train)

    # 2. Shuffled targets must not beat B1 on validate.
    shuffled_y = np.random.default_rng(SEED).permutation(y_tr)
    shuffled = fit(x_tr, shuffled_y, features, params, rounds=best_iteration + 1)
    shuffled_rep = evaluate(val_rows, predict(shuffled, x_va, features), base_train)["model"]
    shuffled_check = {
        "shuffled_validate_log_rmse": shuffled_rep["overall"]["log_rmse"],
        "b1_validate_log_rmse": validate["B1"]["overall"]["log_rmse"],
    }
    shuffled_check["passed"] = (
        shuffled_check["shuffled_validate_log_rmse"] >= shuffled_check["b1_validate_log_rmse"]
    )

    # 3. Refit on train + validate; score the test season once.
    x_fit = np.vstack([x_tr, x_va])
    y_fit = np.concatenate([y_tr, y_va])
    final = fit(x_fit, y_fit, features, params, rounds=best_iteration + 1)
    test = evaluate(test_rows, predict(final, x_te, features), Baselines.fit(train_rows + val_rows))

    bar = BAR[variant]
    beat = beats(test["model"]["overall"], test[bar]["overall"])
    artifact = bytes(final.save_raw("json"))
    all_rows = train_rows + val_rows + test_rows
    return TrainResult(
        variant=variant,
        features=features,
        splits=splits,
        params=params,
        search=search,
        best_iteration=best_iteration,
        metrics={
            "validate": validate,
            "test": test,
            "bar": bar,
            "beats_bar_on_test": beat,
            "shuffled_target_check": shuffled_check,
        },
        row_counts={
            "train": len(train_rows),
            "validate": len(val_rows),
            "test": len(test_rows),
            "skipped": {lab: dict(t.skipped) for lab, t in sorted(tables.items())},
            "missing_share": {
                f: round(v, 4) for f, v in missing_shares(all_rows).items() if f in features
            },
        },
        passed=beat and shuffled_check["passed"],
        data_fingerprint=fingerprint(
            features, [(train_rows, x_tr), (val_rows, x_va), (test_rows, x_te)]
        ),
        artifact=artifact,
        artifact_sha256=hashlib.sha256(artifact).hexdigest(),
        booster=final,
    )


def git_state() -> tuple[str | None, bool | None]:
    root = Path(__file__).resolve().parents[3]
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None, None
    return commit, bool(dirty)


def store(session: Session, result: TrainResult, *, today: date | None = None) -> ValuationModel:
    """Insert the model, or return the identical one already stored. A passing
    model becomes the active one for its variant; a failing one never does."""
    existing = session.scalar(
        select(ValuationModel).where(
            ValuationModel.variant == result.variant,
            ValuationModel.artifact_sha256 == result.artifact_sha256,
        )
    )
    model = existing
    if model is None:
        commit, dirty = git_state()
        day = today or date.today()
        model = ValuationModel(
            version=f"{result.variant}-{day:%Y%m%d}-{result.artifact_sha256[:8]}",
            variant=result.variant,
            algorithm="xgboost",
            library_versions={
                "xgboost": xgb.__version__,
                "numpy": np.__version__,
                "python": platform.python_version(),
            },
            features=list(result.features),
            train_seasons=result.splits.train,
            validate_seasons=result.splits.validate,
            test_seasons=result.splits.test,
            snapshot_rule={
                "snapshot": "30 June after the season",
                "target_window_days": TARGET_WINDOW.days,
                "min_minutes": PER90_MIN_MINUTES,
                "first_feature_season": FIRST_FEATURE_SEASON,
            },
            data_fingerprint=result.data_fingerprint,
            params={**FIXED, **result.params, "num_boost_round": result.best_iteration + 1},
            search=result.search,
            best_iteration=result.best_iteration,
            seed=SEED,
            metrics=result.metrics,
            row_counts=result.row_counts,
            passed=result.passed,
            artifact=result.artifact,
            artifact_sha256=result.artifact_sha256,
            git_commit=commit,
            git_dirty=dirty,
            is_active=False,
            trained_at=datetime.now(UTC),
        )
        session.add(model)
        session.flush()
    if model.passed and not model.is_active:
        session.execute(
            update(ValuationModel)
            .where(ValuationModel.variant == model.variant, ValuationModel.is_active)
            .values(is_active=False)
        )
        session.flush()
        model.is_active = True
        session.flush()
    return model


def print_report(result: TrainResult) -> None:
    m = result.metrics
    print(f"\n=== {result.variant} (must beat {m['bar']}) ===")
    print(
        f"seasons: train {result.splits.train}, validate {result.splits.validate},"
        f" test {result.splits.test}; rows {result.row_counts['train']}/"
        f"{result.row_counts['validate']}/{result.row_counts['test']}"
    )
    print(f"chosen: {result.params}, trees {result.best_iteration + 1}")
    for split in ("validate", "test"):
        print(f"\n  {split}: {'':10}{'n':>5}{'logRMSE':>9}{'logMAE':>8}{'MdAPE':>8}{'bias':>8}")
        for name in ("model", *BASELINES):
            o = m[split][name]["overall"]
            print(
                f"    {name:16}{o['n']:>5}{o['log_rmse']:>9.3f}{o['log_mae']:>8.3f}"
                f"{o['mdape']:>8.1%}{o['bias']:>+8.3f}"
            )
    print("\n  test by position (logRMSE / MdAPE):")
    print(f"    {'':6}{'n':>5}" + "".join(f"{n:>16}" for n in ("model", *BASELINES)))
    for pos, o in m["test"]["model"]["by_position"].items():
        cells = "".join(
            f"{m['test'][n]['by_position'][pos]['log_rmse']:>8.3f}"
            f"{m['test'][n]['by_position'][pos]['mdape']:>8.1%}"
            for n in ("model", *BASELINES)
        )
        print(f"    {pos:6}{o['n']:>5}{cells}")
    print("\n  test by value band (MdAPE):")
    for b, o in m["test"]["model"]["by_band"].items():
        if o["n"]:
            cells = "".join(f"{m['test'][n]['by_band'][b]['mdape']:>8.1%}" for n in BASELINES)
            print(f"    {b:7}{o['n']:>5}  model {o['mdape']:>6.1%}   B1/B2/B3 {cells}")
    s = m["shuffled_target_check"]
    print(
        f"\n  shuffled-target check: {s['shuffled_validate_log_rmse']:.3f} vs B1"
        f" {s['b1_validate_log_rmse']:.3f} -> {'ok' if s['passed'] else 'LEAK SUSPECTED'}"
    )
    verdict = "BEATS" if m["beats_bar_on_test"] else "DOES NOT BEAT"
    print(f"  result: {verdict} {m['bar']} on test (log-RMSE and MdAPE both required)")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    with SessionLocal() as session:
        tables = {lab: build(session, lab) for lab in completed_seasons(session)}
    results = [train_variant(tables, v) for v in VARIANTS]
    for r in results:
        print_report(r)
    with SessionLocal() as session, session.begin():
        for r in results:
            model = store(session, r)
            summary = score(session, model)
            print(
                f"\n{model.version}: id {model.id}, active {model.is_active},"
                f" passed {model.passed}; predictions {summary}"
            )


if __name__ == "__main__":
    main()
