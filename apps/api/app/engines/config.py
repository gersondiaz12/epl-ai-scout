"""Every weight and threshold the engines use. Nothing else defines one
(tests/test_engine_needs.py checks). Starting values, documented, not tuned.
CONFIG_VERSION is stamped on every response, so a change is visible.
"""

import hashlib
import json
import math

from app.metrics import PER90_MIN_MINUTES

# Transfermarkt's detailed positions, grouped into slots, in display order.
SLOTS = ("GK", "CB", "LB", "RB", "DM", "CM", "AM", "LW", "RW", "ST")
SLOT_LABELS = {
    "GK": "Goalkeeper",
    "CB": "Centre-back",
    "LB": "Left-back",
    "RB": "Right-back",
    "DM": "Defensive midfield",
    "CM": "Central midfield",
    "AM": "Attacking midfield",
    "LW": "Left wing",
    "RW": "Right wing",
    "ST": "Striker",
}
POSITION_SLOT = {
    "Goalkeeper": "GK",
    "Centre-Back": "CB",
    "Left-Back": "LB",
    "Right-Back": "RB",
    "Defensive Midfield": "DM",
    "Central Midfield": "CM",
    "Attacking Midfield": "AM",
    "Left Winger": "LW",
    "Left Midfield": "LW",
    "Right Winger": "RW",
    "Right Midfield": "RW",
    "Centre-Forward": "ST",
    "Second Striker": "ST",
}
# The FPL group a slot's performance pool widens to when the slot pool is small.
SLOT_GROUP = {
    "GK": "GK",
    "CB": "DEF",
    "LB": "DEF",
    "RB": "DEF",
    "DM": "MID",
    "CM": "MID",
    "AM": "MID",
    "LW": "MID",
    "RW": "MID",
    "ST": "FWD",
}

# Per-90 metrics that rank a player in a slot: (metric, higher_is_better).
# Output and activity, not quality: these are the only per-90s we may hold.
SLOT_METRICS: dict[str, tuple[tuple[str, bool], ...]] = {
    "GK": (("saves", True), ("xg_conceded", False)),
    "CB": (("cbi", True), ("tackles", True), ("recoveries", True), ("xg", True)),
    "LB": (("xa", True), ("tackles", True), ("recoveries", True), ("cbi", True)),
    "RB": (("xa", True), ("tackles", True), ("recoveries", True), ("cbi", True)),
    "DM": (("recoveries", True), ("tackles", True), ("cbi", True), ("xa", True)),
    "CM": (("xa", True), ("recoveries", True), ("tackles", True), ("xg", True)),
    "AM": (("xa", True), ("xg", True), ("ga", True)),
    "LW": (("xa", True), ("xg", True), ("ga", True)),
    "RW": (("xa", True), ("xg", True), ("ga", True)),
    "ST": (("xg", True), ("goals", True), ("xa", True)),
}
METRIC_LABELS = {
    "saves": "saves",
    "xg_conceded": "xG conceded",
    "cbi": "clearances, blocks and interceptions",
    "tackles": "tackles",
    "recoveries": "recoveries",
    "xg": "xG",
    "xa": "xA",
    "ga": "goals + assists",
    "goals": "goals",
}

# ---------- Squad needs ----------

NEED_WEIGHTS = {
    "depth": 0.25,
    "age": 0.15,
    "concentration": 0.15,
    "contract": 0.15,
    "incumbent_quality": 0.30,
}
# Players a slot should have cover for (main position = 1, other position = 0.5).
REQUIRED_DEPTH = {
    "GK": 2,
    "CB": 4,
    "LB": 2,
    "RB": 2,
    "DM": 2,
    "CM": 3,
    "AM": 2,
    "LW": 2,
    "RW": 2,
    "ST": 2,
}
OTHER_POSITION_COVER = 0.5
# Backup keepers rarely play, so goalkeeper depth counts every keeper in the
# squad; other slots count only players with league minutes this season.
DEPTH_COUNTS_UNUSED = ("GK",)
# One keeper plays every minute by design, so goalkeeper minutes concentration
# isn't scored (weight 0; the need is the weighted mean of the rest).
CONCENTRATION_NOT_SCORED = ("GK",)
OLD_AGE = 31  # "31 or older"
# Keepers play into their mid-30s, so their age risk starts later.
OLD_AGE_BY_SLOT = {"GK": 34}
CONTRACT_HORIZON_DAYS = 365  # "expiring within the next 12 months"
PERFORMANCE_MIN_MINUTES = PER90_MIN_MINUTES  # 270: per-90s below this are too noisy
SLOT_POOL_MIN = 10  # smaller slot pools widen to the slot's FPL group
NEUTRAL = 0.5  # the score of a component whose data is missing (always flagged)
# Severity bands on the need score. A league-average slot scores about 0.225
# (concentration and incumbent level at the league middle, nothing else).
SEVERITY = (("high", 0.6), ("medium", 0.45), ("low", 0.3))  # below 0.3: "none"
DECIMALS = 6  # every score is rounded to this before combining and sorting


# ---------- Target ranking ----------

TARGET_WEIGHTS = {
    "position_fit": 0.20,
    "performance": 0.30,
    "style": 0.20,
    "age_fit": 0.15,
    "value_gap": 0.15,
}
OTHER_POSITION_FIT = 0.5  # the need's slot is one of the candidate's other positions
CANDIDATE_MIN_MINUTES = PER90_MIN_MINUTES  # 270: performance must be measurable
# A club "succeeds with" a player who has a style vector, scores at least
# SUCCESS_PERCENTILE on their own main position's metrics, and played at least
# SUCCESS_MINUTES_SHARE of the club's league match minutes this season.
SUCCESS_PERCENTILE = 60
SUCCESS_MINUTES_SHARE = 0.5
# Age fit: 0 at or below AGE_FIT[0], rising to 1 at AGE_FIT[1], 1 until
# AGE_FIT[2], falling to 0 at AGE_FIT[3] and above.
AGE_FIT = (18, 22, 27, 33)
# log(predicted / current) at which the value gap scores 0 or 1: the model
# valuing a player at half or double Transfermarkt.
VALUE_GAP_SATURATION = math.log(2)
VALUATION_VARIANT = "with_prev"  # the active model whose bargain signal is used

# Tactical fit (playstyle archetypes, app/similarity/archetypes.py). Off by
# default: rankings, weights and CONFIG_VERSION are then exactly as before.
# On: half of style's weight moves to tactical_fit, so playstyle isn't counted
# twice and the weights still sum to 1.
TACTICAL_FIT_ENABLED = False
TACTICAL_FIT_WEIGHTS = {
    "position_fit": 0.20,
    "performance": 0.30,
    "style": 0.10,
    "tactical_fit": 0.10,
    "age_fit": 0.15,
    "value_gap": 0.15,
}
# Left out of CONFIG_VERSION while the flag is off, so the version (and saved
# shortlists' "rules changed" check) is unchanged until it's switched on.
_FLAGGED = ("TACTICAL_FIT_ENABLED", "TACTICAL_FIT_WEIGHTS")


def target_weights() -> dict[str, float]:
    """The ranking's weights: TARGET_WEIGHTS unless tactical fit is on."""
    return TACTICAL_FIT_WEIGHTS if TACTICAL_FIT_ENABLED else TARGET_WEIGHTS


def _version() -> str:
    values = {
        k: v
        for k, v in globals().items()
        if k.isupper()
        and k != "CONFIG_VERSION"
        and not k.startswith("_")
        and (TACTICAL_FIT_ENABLED or k not in _FLAGGED)
    }
    return hashlib.sha256(json.dumps(values, sort_keys=True, default=str).encode()).hexdigest()[:12]


CONFIG_VERSION = _version()
