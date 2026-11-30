"""The baselines a model must beat, fitted only on the rows passed to fit().

- B1: median log value per (age band, position); falls back to the position
  median, then the overall median. The bar for the no_prev model.
- B2: the previous value carried forward (the value at the previous snapshot).
  The bar for the with_prev model. Rows with no previous value fall back to B1.
- B3: B2 times the median one-year growth for the age band, for context
  (how much market drift explains). Falls back like B2.
"""

from dataclasses import dataclass
from math import log
from statistics import median

from app.valuation.features import FeatureRow

AGE_BANDS = ((21, "<=21"), (24, "22-24"), (27, "25-27"), (30, "28-30"))


def age_band(age: float | None) -> str | None:
    if age is None:
        return None
    for upper, name in AGE_BANDS:
        if age < upper + 1:
            return name
    return "31+"


def position(row: FeatureRow) -> str:
    for pos in ("GK", "DEF", "MID", "FWD"):
        if row.features[f"pos_{pos.lower()}"] == 1.0:
            return pos
    return "unknown"


def target_log(row: FeatureRow) -> float:
    return log(row.target_value_eur)


@dataclass
class Baselines:
    by_band_position: dict[tuple[str, str], float]
    by_position: dict[str, float]
    overall: float
    growth_by_band: dict[str, float]
    growth_overall: float

    @classmethod
    def fit(cls, rows: list[FeatureRow]) -> "Baselines":
        groups: dict[tuple[str, str], list[float]] = {}
        by_pos: dict[str, list[float]] = {}
        growth: dict[str, list[float]] = {}
        for r in rows:
            y, pos, ab = target_log(r), position(r), age_band(r.features["age"])
            by_pos.setdefault(pos, []).append(y)
            if ab is not None:
                groups.setdefault((ab, pos), []).append(y)
            prev = r.features["log_prev_value"]
            if prev is not None and ab is not None:
                growth.setdefault(ab, []).append(y - prev)
        all_growth = [g for gs in growth.values() for g in gs]
        return cls(
            by_band_position={k: median(v) for k, v in groups.items()},
            by_position={k: median(v) for k, v in by_pos.items()},
            overall=median(target_log(r) for r in rows),
            growth_by_band={k: median(v) for k, v in growth.items()},
            growth_overall=median(all_growth) if all_growth else 0.0,
        )

    def b1(self, row: FeatureRow) -> float:
        pos, ab = position(row), age_band(row.features["age"])
        if (ab, pos) in self.by_band_position:
            return self.by_band_position[(ab, pos)]
        return self.by_position.get(pos, self.overall)

    def b2(self, row: FeatureRow) -> float:
        prev = row.features["log_prev_value"]
        return self.b1(row) if prev is None else prev

    def b3(self, row: FeatureRow) -> float:
        prev = row.features["log_prev_value"]
        if prev is None:
            return self.b1(row)
        ab = age_band(row.features["age"])
        return prev + self.growth_by_band.get(ab, self.growth_overall)

    def predict(self, name: str, rows: list[FeatureRow]) -> list[float]:
        fn = {"B1": self.b1, "B2": self.b2, "B3": self.b3}[name]
        return [fn(r) for r in rows]
