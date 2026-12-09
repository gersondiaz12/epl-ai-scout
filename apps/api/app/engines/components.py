"""The engines' formulas. Each returns a score in [0, 1], rounded to
config.DECIMALS; nothing else in the engines turns numbers into scores."""

from app.engines.config import DECIMALS, SEVERITY
from app.metrics import percentile


def rounded(x: float) -> float:
    return round(x, DECIMALS)


def clip01(x: float) -> float:
    return min(1.0, max(0.0, x))


def depth(cover: float, required: int) -> float:
    """Missing cover as a share of the cover required: 0 when covered."""
    return rounded(clip01((required - cover) / required))


def share(part: float, whole: float) -> float:
    """part / whole (both >= 0, whole > 0)."""
    return rounded(clip01(part / whole))


def concentration(top_share: float, league_top_shares: list[float]) -> float:
    """How concentrated the club's slot minutes are compared with every
    club's: the percentile of its top player's share among all clubs' top
    shares in the slot (ties count half), over 100."""
    return rounded(percentile(top_share, league_top_shares) / 100)


def incumbent_quality(level: float) -> float:
    """1 - the incumbents' mean percentile / 100: 1 when they're the league's worst."""
    return rounded(clip01(1 - level / 100))


def combine(scores: dict[str, float | None], weights: dict[str, float]) -> float:
    """The weighted mean of the scored components. A component that isn't
    scored for this slot has score None and weight 0, and is left out."""
    used = {k: w for k, w in weights.items() if w > 0 and scores[k] is not None}
    return rounded(sum(w * scores[k] for k, w in used.items()) / sum(used.values()))


def severity(score: float) -> str:
    for label, floor in SEVERITY:
        if score >= floor:
            return label
    return "none"


# ---------- Target ranking ----------


def position_fit(main: bool, other_fit: float) -> float:
    """1 when the need's slot is the candidate's main position, else `other_fit`."""
    return rounded(1.0 if main else other_fit)


def performance_vs(candidate: float, incumbent: float | None) -> float:
    """0.5 + (candidate - incumbent) / 100, clipped: 0.5 = level with the
    club's incumbents. With no measured incumbent: candidate / 100."""
    if incumbent is None:
        return rounded(clip01(candidate / 100))
    return rounded(clip01(0.5 + (candidate - incumbent) / 100))


def age_fit(age: int, bounds: tuple[int, int, int, int]) -> float:
    """Piecewise linear: 0 at or below a, 1 from b to c, 0 at or above d."""
    a, b, c_, d = bounds
    if age <= a or age >= d:
        return 0.0
    if age < b:
        return rounded((age - a) / (b - a))
    if age <= c_:
        return 1.0
    return rounded((d - age) / (d - c_))


def value_gap(bargain_log: float, saturation: float) -> float:
    """0.5 + log(predicted / current) / (2 * saturation), clipped: 0.5 when
    the model agrees with Transfermarkt, 1 at `saturation` above."""
    return rounded(clip01(0.5 + bargain_log / (2 * saturation)))


def style(similarities: list[float]) -> float:
    """The best similarity (0-100) to a player the club succeeds with, / 100."""
    return rounded(max(similarities) / 100)


def tactical_fit(same_minutes: float, total_minutes: float) -> float:
    """The share of the club's successful players' minutes (those with an
    archetype in the candidate's group) played by the candidate's archetype."""
    return rounded(clip01(same_minutes / total_minutes))
