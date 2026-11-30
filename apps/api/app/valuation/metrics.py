"""Error metrics for market-value predictions, all from log values.

- log_rmse, log_mae: error of log(predicted) - log(actual), i.e. relative error;
- mdape: median |predicted - actual| / actual, in EUR;
- bias: mean of log(predicted) - log(actual); positive means over-valuing.

Reported overall, per position (GK/DEF/MID/FWD) and per actual-value band.
"""

from math import exp, sqrt
from statistics import median

BANDS = (("<5m", 0, 5e6), ("5-20m", 5e6, 20e6), ("20-50m", 20e6, 50e6), (">50m", 50e6, None))


def summarize(actual_log: list[float], predicted_log: list[float]) -> dict:
    n = len(actual_log)
    if n == 0:
        return {"n": 0}
    residuals = [p - a for a, p in zip(actual_log, predicted_log, strict=True)]
    ape = [abs(exp(p) - exp(a)) / exp(a) for a, p in zip(actual_log, predicted_log, strict=True)]
    return {
        "n": n,
        "log_rmse": round(sqrt(sum(r * r for r in residuals) / n), 6),
        "log_mae": round(sum(abs(r) for r in residuals) / n, 6),
        "mdape": round(median(ape), 6),
        "bias": round(sum(residuals) / n, 6),
    }


def band(value_eur: float) -> str:
    for name, low, high in BANDS:
        if value_eur >= low and (high is None or value_eur < high):
            return name
    raise ValueError(value_eur)


def report(positions: list[str], actual_log: list[float], predicted_log: list[float]) -> dict:
    """Overall, per position and per band of the actual value."""

    def subset(keep):
        idx = [i for i in range(len(actual_log)) if keep(i)]
        return summarize([actual_log[i] for i in idx], [predicted_log[i] for i in idx])

    return {
        "overall": summarize(actual_log, predicted_log),
        "by_position": {
            pos: subset(lambda i, pos=pos: positions[i] == pos) for pos in sorted(set(positions))
        },
        "by_band": {
            name: subset(lambda i, name=name: band(exp(actual_log[i])) == name)
            for name, *_ in BANDS
        },
    }
