"""Style vectors: per-90 rates over a two-season window, normalised within
the position group. Pure functions; app.similarity.build does the I/O.

- Window: the previous complete season plus the current season to date,
  summed before dividing, so each season counts by its minutes.
- Metrics, in this fixed order: xG, xA, tackles, CBI, recoveries per 90.
  Goals and assists are left out (finishing and teammate noise, and mostly
  repeat xG/xA); xG conceded, goals conceded and clean sheets describe the
  team, not the player.
- z = (per90 - mean) / sd within the position group, with mean and sd taken
  over the players who get a vector in the same build (population sd), then
  clipped to +/-CLIP and multiplied by the group's weight.
- Goalkeepers get no vector: every allowed keeper metric mostly reflects the
  defence in front of them, and shot-stopping quality isn't available.
"""

import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal
from math import sqrt

from app.metrics import percentile

BUILDER_VERSION = "1"
METRICS = ("xg", "xa", "tackles", "cbi", "recoveries")
LABELS = {
    "xg": "xG",
    "xa": "xA",
    "tackles": "Tackles",
    "cbi": "Clearances, blocks, interceptions",
    "recoveries": "Recoveries",
}
# A weight of 0 stores 0 in that dimension. Forwards' CBI is mostly set-piece
# clearances and unstable season to season. Fixed and documented; not tuned.
WEIGHTS: dict[str, tuple[float, ...]] = {
    "DEF": (1.0, 1.0, 1.0, 1.0, 1.0),
    "MID": (1.0, 1.0, 1.0, 1.0, 1.0),
    "FWD": (1.0, 1.0, 1.0, 0.0, 1.0),
}
CLIP = 3.0
# About ten full matches: below ~600 minutes the per-90s don't hold from one
# season to the next (xA r=0.43, defenders' tackles r=0.21); from 600-900 the
# main dimensions do (xG 0.77, CBI 0.86).
MIN_MINUTES = 900


@dataclass(frozen=True)
class PlayerInput:
    """One player's totals over the window."""

    player_id: int
    position: str  # GK/DEF/MID/FWD, the current-season FPL position
    minutes_window: int
    minutes_current: int
    totals: dict[str, Decimal | int]  # metric -> total over the window


def per90s(p: PlayerInput) -> dict[str, float]:
    return {m: float(p.totals[m]) / p.minutes_window * 90 for m in METRICS}


def reference(rates: list[dict[str, float]]) -> dict[str, dict[str, float]]:
    """Mean and population sd of each metric over one position group."""
    n = len(rates)
    out = {}
    for m in METRICS:
        values = [r[m] for r in rates]
        mean = sum(values) / n
        sd = sqrt(sum((v - mean) ** 2 for v in values) / n)
        out[m] = {"mean": mean, "sd": sd, "n": n}
    return out


def zscores(
    rate: dict[str, float], ref: dict[str, dict[str, float]], weights: tuple[float, ...]
) -> list[float]:
    """Clipped, weighted z-scores in METRICS order. A metric with no spread
    in the group carries no information and scores 0."""
    out = []
    for m, w in zip(METRICS, weights, strict=True):
        sd = ref[m]["sd"]
        z = 0.0 if sd == 0 else (rate[m] - ref[m]["mean"]) / sd
        out.append(max(-CLIP, min(CLIP, z)) * w)
    return out


def similarity(distance: float, pool: list[float]) -> float:
    """0-100: the share of `pool` (distances from one player to every other
    vector in their group) further away than `distance`; ties count half.
    The score the API and the target ranking both use."""
    return percentile(distance, pool, higher_is_better=False)


def fingerprint(inputs: list[PlayerInput], window: list[str]) -> str:
    """SHA-256 of the sorted inputs and every builder setting: the same data
    and settings always give the same fingerprint."""
    payload = {
        "builder": BUILDER_VERSION,
        "window": window,
        "metrics": METRICS,
        "weights": WEIGHTS,
        "clip": CLIP,
        "min_minutes": MIN_MINUTES,
        "inputs": [
            [p.player_id, p.position, p.minutes_window, p.minutes_current]
            + [str(p.totals[m]) for m in METRICS]
            for p in sorted(inputs, key=lambda p: p.player_id)
        ],
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
