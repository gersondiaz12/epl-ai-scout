"""Slot performance: a player's mean per-90 percentile on the slot's metrics
(config.SLOT_METRICS), against the league players whose main position is the
slot and who have enough minutes. A slot pool smaller than SLOT_POOL_MIN
widens to the slot's FPL group."""

from dataclasses import dataclass

from app.engines.config import PERFORMANCE_MIN_MINUTES, SLOT_GROUP, SLOT_METRICS, SLOT_POOL_MIN
from app.engines.inputs import League, PlayerIn
from app.metrics import per90, percentile


@dataclass(frozen=True)
class Performance:
    score: float | None  # mean percentile 0-100; None: under the minutes or no metric
    metrics: dict[str, dict]  # metric -> {per90, percentile}
    pool: str  # the slot, or the FPL group it widened to
    pool_size: int


def total(p: PlayerIn, metric: str) -> float | None:
    if metric == "ga":
        g, a = p.totals["goals"], p.totals["assists"]
        return None if g is None or a is None else g + a
    return p.totals[metric]


def rate(p: PlayerIn, metric: str) -> float | None:
    t = total(p, metric)
    return None if t is None else per90(t, p.season_minutes)


def slot_performance(
    league: League, slot: str, players: set[int] | None = None
) -> dict[int, Performance]:
    """Performance in `slot` for `players` (default: everyone whose main slot
    it is), always against the slot's own pool."""
    eligible = [p for p in league.players if p.season_minutes >= PERFORMANCE_MIN_MINUTES]
    pool_players = [p for p in eligible if p.main_slot == slot]
    pool_name = slot
    if len(pool_players) < SLOT_POOL_MIN:
        pool_players = [p for p in eligible if p.group == SLOT_GROUP[slot]]
        pool_name = SLOT_GROUP[slot]
    pools = {
        m: [v for p in pool_players if (v := rate(p, m)) is not None] for m, _ in SLOT_METRICS[slot]
    }
    out = {}
    for p in league.players:
        if (p.main_slot != slot) if players is None else (p.player_id not in players):
            continue
        metrics = {}
        for m, higher in SLOT_METRICS[slot]:
            v = rate(p, m)
            if v is not None and pools[m]:
                metrics[m] = {
                    "per90": round(v, 4),
                    "percentile": round(percentile(v, pools[m], higher), 1),
                }
        score = (
            round(sum(x["percentile"] for x in metrics.values()) / len(metrics), 1)
            if metrics
            else None
        )
        out[p.player_id] = Performance(score, metrics, pool_name, len(pool_players))
    return out


def incumbent_level(slot_players: list[PlayerIn], perf: dict[int, Performance]) -> float | None:
    """Season-minutes-weighted mean performance of the slot players with a
    measured performance; None when none is measured."""
    measured = [p for p in slot_players if perf[p.player_id].score is not None]
    if not measured:
        return None
    weight = sum(p.season_minutes for p in measured)
    return sum(p.season_minutes * perf[p.player_id].score for p in measured) / weight
