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
