"""Score players with a stored model and write the bargain signal.

    uv run python -m app.valuation.predict              # every active model
    uv run python -m app.valuation.predict --model-id 3

A model scores its test season's features (the season it never saw):
- players with a post-season value get split "test", with the actual value;
- players in the current season also get the bargain signal: predicted value
  minus their latest Transfermarkt value, with that value's date stored,
  since the prediction is for the season-end snapshot and the value may be
  more recent.
Current players with no completed league season of at least 270 minutes get
no prediction and are counted by reason. Re-running writes nothing unless an
input (e.g. a newer current value) changed.
"""

import argparse
from collections import Counter
from datetime import date
from math import exp, log

import numpy as np
import xgboost as xgb
from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import PlayerSeasonStats, Season, ValuationModel, ValuationPrediction
from app.valuation.features import FeatureRow, build, latest_values, totals

KEYS = ("model_id", "player_id", "season_id")


def features_matrix(rows: list[FeatureRow], features: tuple[str, ...]) -> np.ndarray:
    return np.array(
        [[np.nan if r.features[f] is None else r.features[f] for f in features] for r in rows],
        dtype=np.float64,
    ).reshape(len(rows), len(features))


def load_booster(model: ValuationModel) -> xgb.Booster:
    booster = xgb.Booster()
    booster.load_model(bytearray(model.artifact))
    return booster


def upsert(session: Session, rows: list[dict]) -> int:
    """Insert, or update only where a value differs; returns rows written."""
    if not rows:
        return 0
    table = ValuationPrediction.__table__
    stmt = pg_insert(ValuationPrediction).values(rows)
    data_cols = [c for c in rows[0] if c not in KEYS]
    stmt = stmt.on_conflict_do_update(
        constraint="uq_valuation_predictions_model_player_season",
        set_={c: stmt.excluded[c] for c in data_cols},
        where=or_(*(table.c[c].is_distinct_from(stmt.excluded[c]) for c in data_cols)),
    )
    return len(session.execute(stmt.returning(ValuationPrediction.id)).all())


def score(session: Session, model: ValuationModel) -> dict:
    features = tuple(model.features)
    label = model.test_seasons[-1]
    season_id = session.scalar(select(Season.id).where(Season.label == label))
    table = build(session, label, require_target=False)
    current = set(
        session.scalars(
            select(PlayerSeasonStats.player_id)
            .join(Season, Season.id == PlayerSeasonStats.season_id)
            .where(Season.is_current)
        )
    )
    latest = latest_values(session, after=None, upto=date.max)
    skipped: Counter = Counter()

    rows = []
    for r in table.rows:
        if r.target_value_id is None and r.player_id not in current:
            skipped["no_actual_value_and_not_current"] += 1
            continue
        rows.append(r)
    preds = (
        [float(p) for p in load_booster(model).predict(
            xgb.DMatrix(features_matrix(rows, features), feature_names=list(features),
                        missing=np.nan)
        )]
        if rows
        else []
    )  # fmt: skip

    out = []
    for r, p in zip(rows, preds, strict=True):
        predicted = round(exp(p))
        cur = latest.get(r.player_id) if r.player_id in current else None
        if r.player_id in current and cur is None:
            skipped["current_player_without_a_value"] += 1
        out.append(
            {
                "model_id": model.id,
                "player_id": r.player_id,
                "season_id": season_id,
                "snapshot_date": r.snapshot,
                "split": "test" if r.target_value_id is not None else "inference",
                "features": r.features,
                "predicted_value_eur": predicted,
                "actual_value_id": r.target_value_id,
                "actual_value_eur": r.target_value_eur,
                "current_value_id": cur.id if cur else None,
                "current_value_eur": cur.value_eur if cur else None,
                "current_valued_on": cur.valued_on if cur else None,
                "bargain_eur": predicted - cur.value_eur if cur else None,
                "bargain_log": (
                    round(p - log(cur.value_eur), 6) if cur and cur.value_eur > 0 else None
                ),
            }
        )

    # Current players this season's features can't score, by reason.
    scored = {r.player_id for r in rows}
    season_totals = totals(session, label)
    for pid in current - scored:
        skipped["under_270_minutes" if pid in season_totals else "no_completed_league_season"] += 1
    return {
        "season": label,
        "rows": len(out),
        "test": sum(1 for o in out if o["split"] == "test"),
        "with_bargain": sum(1 for o in out if o["bargain_eur"] is not None),
        "written": upsert(session, out),
        "current_players": len(current),
        "skipped": dict(skipped),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model-id", type=int, help="score with this model, active or not")
    args = parser.parse_args()
    with SessionLocal() as session, session.begin():
        stmt = select(ValuationModel)
        stmt = (
            stmt.where(ValuationModel.id == args.model_id)
            if args.model_id
            else stmt.where(ValuationModel.is_active)
        )
        models = list(session.scalars(stmt.order_by(ValuationModel.id)))
        if not models:
            print("no model to score with (none active; pass --model-id)")
        for m in models:
            print(f"{m.version}: {score(session, m)}")


if __name__ == "__main__":
    main()
