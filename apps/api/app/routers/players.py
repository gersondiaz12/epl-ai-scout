from collections import defaultdict
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.metrics import (
    METRICS,
    METRICS_BY_POSITION,
    PER90_MIN_MINUTES,
    Totals,
    per90,
    per90_values,
    percentile,
    sum_totals,
)
from app.models import (
    PlayerMarketValue,
    PlayerSeasonStats,
    PlayerSeasonTotals,
    Position,
    Season,
    ValuationModel,
    ValuationPrediction,
)
from app.queries import age_on, club_ref, current_row, get_season, row_totals, season_rows
from app.schemas import (
    ClubSeasonTotals,
    MarketValueOut,
    Per90,
    PercentileRow,
    Percentiles,
    PlayerOut,
    SeasonTotals,
    ValuationOut,
)

router = APIRouter(prefix="/players", tags=["players"])

# The headline estimate is the with_prev model: it uses last year's value as
# well as the season's stats, and had the lower test error of the two variants.
# The no_prev model is shown beside it as a stats-only estimate.
PROFILE_VARIANT = "with_prev"
STATS_ONLY_VARIANT = "no_prev"

SessionDep = Annotated[Session, Depends(get_session)]
SeasonQuery = Annotated[
    str | None, Query(description="Season label, e.g. 2026-27. Default: current.")
]


def build_percentiles(position: Position, totals: Totals, pool: list[Totals]) -> Percentiles:
    """Rank the player's per-90 rates against same-position players with enough minutes."""
    eligible = [t for t in pool if t.minutes >= PER90_MIN_MINUTES]
    if totals.minutes < PER90_MIN_MINUTES or not eligible:
        return Percentiles(pool_size=len(eligible), min_minutes=PER90_MIN_MINUTES, rows=None)
    rows = []
    for key in METRICS_BY_POSITION[position]:
        metric = METRICS[key]
        value = per90(metric.total(totals), totals.minutes)
        pool_values = [per90(metric.total(t), t.minutes) for t in eligible]
        rows.append(
            PercentileRow(
                key=key,
                label=metric.label,
                per90=value,
                percentile=percentile(value, pool_values, metric.higher_is_better),
                higher_is_better=metric.higher_is_better,
            )
        )
    return Percentiles(pool_size=len(eligible), min_minutes=PER90_MIN_MINUTES, rows=rows)


def latest_market_value(session: Session, player_id: int) -> MarketValueOut | None:
    value = session.scalar(
        select(PlayerMarketValue)
        .where(PlayerMarketValue.player_id == player_id)
        .order_by(PlayerMarketValue.valued_on.desc())
        .limit(1)
    )
    if value is None:
        return None
    return MarketValueOut(value_eur=value.value_eur, valued_on=value.valued_on, source=value.source)


def valuation(
    session: Session, player_id: int, position: Position, variant: str = PROFILE_VARIANT
) -> ValuationOut:
    """The active model's stored prediction; read as stored, never recomputed."""
    empty = dict.fromkeys(ValuationOut.model_fields)
    model = session.scalar(
        select(ValuationModel).where(ValuationModel.is_active, ValuationModel.variant == variant)
    )
    if model is None:
        return ValuationOut(**{**empty, "unavailable_reason": "no_active_model"})
    feature_season = model.test_seasons[-1]
    by_position = model.metrics["test"]["model"]["by_position"].get(position.value, {})
    known = {
        **empty,
        "model_version": model.version,
        "feature_season": feature_season,
        "typical_error": by_position.get("mdape"),
        "typical_error_rows": by_position.get("n"),
    }
    pred = session.scalar(
        select(ValuationPrediction).where(
            ValuationPrediction.model_id == model.id,
            ValuationPrediction.player_id == player_id,
            ValuationPrediction.current_value_id.is_not(None),
        )
    )
    if pred is None:
        played = session.scalar(
            select(PlayerSeasonTotals.minutes)
            .join(Season)
            .where(Season.label == feature_season, PlayerSeasonTotals.player_id == player_id)
        )
        if played is None:
            reason = "no_completed_season"
        elif played < PER90_MIN_MINUTES:
            reason = "under_270_minutes"
        else:
            reason = "no_market_value"  # scored, but no Transfermarkt value to compare with
        return ValuationOut(**{**known, "unavailable_reason": reason})
    return ValuationOut(
        **{
            **known,
            "estimate_for": pred.snapshot_date,
            "predicted_value_eur": pred.predicted_value_eur,
            "current_value_eur": pred.current_value_eur,
            "current_valued_on": pred.current_valued_on,
            "gap_eur": pred.bargain_eur,
        }
    )


@router.get("/{player_id}")
def get_player(player_id: int, session: SessionDep, season: SeasonQuery = None) -> PlayerOut:
    s = get_season(session, season)
    all_rows = season_rows(session, s.id)

    by_player: dict[int, list[PlayerSeasonStats]] = defaultdict(list)
    for r in all_rows:
        by_player[r.player_id].append(r)
    rows = by_player.get(player_id)
    if not rows:
        raise HTTPException(404, f"Player {player_id} has no league record in {s.label}")

    current = current_row(rows)
    position = current.position
    totals = sum_totals(row_totals(r) for r in rows)
    # Comparison pool: every player whose current position matches, totals across clubs.
    pool = [
        sum_totals(row_totals(r) for r in player_rows)
        for player_rows in by_player.values()
        if current_row(player_rows).position == position
    ]
    player = current.player
    return PlayerOut(
        id=player.id,
        name=player.name,
        display_name=player.display_name,
        birth_date=player.birth_date,
        age=age_on(player.birth_date, date.today()),
        position=position,
        season=s.label,
        club=club_ref(current),
        totals=SeasonTotals(
            appearances=totals.appearances,
            minutes=totals.minutes,
            goals=totals.goals,
            assists=totals.assists,
        ),
        by_club=[
            ClubSeasonTotals(
                club=club_ref(r),
                is_current_club=r.is_current_club,
                appearances=r.appearances,
                minutes=r.minutes,
                goals=r.goals,
                assists=r.assists,
            )
            for r in sorted(rows, key=lambda r: not r.is_current_club)
        ],
        per90=Per90(**per90_values(totals)),
        percentiles=build_percentiles(position, totals, pool),
        market_value=latest_market_value(session, player.id),
        valuation=valuation(session, player.id, position),
        valuation_stats_only=valuation(session, player.id, position, STATS_ONLY_VARIANT),
    )
