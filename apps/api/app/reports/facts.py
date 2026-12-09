"""The facts a scouting report may use: one player's row of the target ranking
for one need, as app.engines.targets.club_targets computed it, and nothing
else. Pure and deterministic.

Claude sees exactly the `facts` dict built here (never the database, never the
other candidates, never the engine's reason strings or ranking note). Every
numeric value has a field id, a unit and a precision, so the grounding
validator can check each number Claude writes against it. Values are rounded
here, once, to the precision the web app shows, so the model never has more
digits than a scout would see.

`facts_hash` is the data version: it covers every value Claude sees, plus the
engine config, valuation model and style build, so it changes whenever
anything that could change the report changes (even FPL data, which has no
snapshot row of its own). The ranking date is left out on purpose: it only
matters through the player's age, which is in the facts, so an unchanged
ranking on a later day is the same report.
"""

import hashlib
import json
import re
from datetime import date
from typing import Any

FACTS_VERSION = 1
# tactical_fit exists only when the engine's TACTICAL_FIT_ENABLED is on; a
# ranking without it gives exactly the facts (and facts_hash) it always did.
COMPONENTS = ("position_fit", "performance", "style", "tactical_fit", "age_fit", "value_gap")

# Text from data sources (names) is data. Strip anything that could read as
# markup or a template, and cap the length.
_UNSAFE = re.compile(r"[\x00-\x1f\x7f<>{}\[\]`\\]")
TEXT_MAX = 80


def clean_text(value: Any) -> str:
    text = _UNSAFE.sub(" ", str(value))
    return re.sub(r"\s+", " ", text).strip()[:TEXT_MAX]


def _r(value: float | None, places: int) -> float | None:
    return None if value is None else round(float(value), places)


class _Facts:
    """Collects facts in a stable order: values, and units for numbers."""

    def __init__(self) -> None:
        self.values: dict[str, Any] = {}
        self.units: dict[str, dict[str, Any]] = {}

    def text(self, field: str, value: Any) -> None:
        if value is not None:
            self.values[field] = clean_text(value)

    def code(self, field: str, value: Any) -> None:
        """An engine code or flag (e.g. a `missing` reason): sent as is."""
        self.values[field] = value

    def number(self, field: str, value: float | None, unit: str, places: int) -> None:
        if value is None:
            return  # absent, never 0: the model can't cite a number it wasn't given
        self.values[field] = int(value) if places == 0 else _r(value, places)
        self.units[field] = {"unit": unit, "places": places}


def build_facts(targets: dict, player_id: int) -> dict | None:
    """The facts for `player_id` in this ranking (`club_targets` output, run with
    no limit), or None if they aren't a ranked candidate."""
    row = next((c for c in targets["candidates"] if c["player_id"] == player_id), None)
    if row is None:
        return None
    f = _Facts()

    f.text("player.name", row["name"])
    f.text("player.club", row["club"]["name"])
    f.number("player.age", row["age"], "years", 0)
    f.number("player.minutes", row["minutes"], "minutes", 0)

    need = targets["need"]
    f.text("need.club", targets["club"]["name"])
    f.text("need.position", targets["label"])
    f.number("need.rank", need["rank"], "rank", 0)
    f.code("need.severity", need["severity"])
    f.number("need.score", need["score"], "score", 2)

    f.number("decision.rank", row["rank"], "rank", 0)
    f.number("decision.candidates_total", targets["candidates_total"], "count", 0)
    f.number("decision.score", row["score"], "score", 2)

    comps = row["components"]
    for name in (n for n in COMPONENTS if n in comps):
        comp = comps[name]
        f.number(f"components.{name}.score", comp["score"], "score", 2)
        f.number(f"components.{name}.weight", comp["weight"], "fraction", 2)
        f.number(f"components.{name}.contribution", comp["contribution"], "score", 2)
        f.code(f"components.{name}.missing", comp["missing"])

    raw = comps["position_fit"]["raw"]
    f.code("components.position_fit.main_slot", raw["main_slot"])
    f.code("components.position_fit.is_main", raw["is_main"])

    raw = comps["performance"]["raw"]
    f.number("components.performance.candidate_percentile", raw["candidate"], "percentile", 1)
    f.number("components.performance.incumbent_level", raw["incumbent_level"], "percentile", 1)
    f.code("components.performance.pool", raw["pool"])
    f.number("components.performance.pool_size", raw["pool_size"], "count", 0)
    for metric, m in raw["metrics"].items():
        base = f"components.performance.metrics.{metric}"
        f.number(f"{base}.per90", m.get("per90"), "per90", 2)
        f.number(f"{base}.percentile", m.get("percentile"), "percentile", 1)

    best = (comps["style"]["raw"].get("compared_with") or [None])[0]
    if best is not None:
        f.text("components.style.best_match.name", best["name"])
        f.code("components.style.best_match.slot", best["main_slot"])
        f.number("components.style.best_match.similarity", best["similarity"], "similarity", 1)

    if "tactical_fit" in comps and comps["tactical_fit"]["raw"].get("candidate"):
        archetype = comps["tactical_fit"]["raw"]["candidate"]["name"]
        f.text("components.tactical_fit.archetype", archetype)

    raw = comps["age_fit"]["raw"]
    f.number("components.age_fit.age", raw.get("age"), "years", 0)
    f.number("components.age_fit.ideal_from", raw["bounds"][1], "years", 0)
    f.number("components.age_fit.ideal_to", raw["bounds"][2], "years", 0)

    raw = comps["value_gap"]["raw"]
    predicted, current = raw.get("predicted_value_eur"), raw.get("current_value_eur")
    f.number("components.value_gap.predicted_value_eur", predicted, "eur", 0)
    f.number("components.value_gap.current_value_eur", current, "eur", 0)
    if raw.get("current_valued_on") is not None:
        f.code("components.value_gap.current_valued_on", _iso(raw["current_valued_on"]))

    # Derived in Python, so the model never does arithmetic.
    cand = f.values.get("components.performance.candidate_percentile")
    inc = f.values.get("components.performance.incumbent_level")
    if cand is not None and inc is not None:
        f.number("derived.performance_gap", cand - inc, "percentile_points", 1)
    if predicted is not None and current:
        f.number("derived.value_gap_pct", (predicted - current) / current, "fraction", 2)

    return {
        "v": FACTS_VERSION,
        "season": targets["season"],
        "config_version": targets["config_version"],
        "style_build_id": targets["inputs"].get("style_build_id"),
        "valuation_model_version": comps["value_gap"]["raw"].get("model_version"),
        # Only with tactical fit on, so the facts are unchanged while it's off.
        **(
            {"archetype_fit_id": targets["inputs"]["archetype_fit_id"]}
            if "archetype_fit_id" in targets["inputs"]
            else {}
        ),
        "values": f.values,
        "units": f.units,
    }


def _iso(value: date | str) -> str:
    return value.isoformat() if isinstance(value, date) else str(value)


def canonical(facts: dict) -> str:
    return json.dumps(facts, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def facts_hash(facts: dict) -> str:
    return hashlib.sha256(canonical(facts).encode()).hexdigest()
