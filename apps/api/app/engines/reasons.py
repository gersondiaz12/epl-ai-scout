"""Plain-language reasons for the target ranking, built only from the raw
numbers each component reports, so the words can't disagree with the scores."""

from app.engines.config import NEUTRAL, OTHER_POSITION_FIT, SLOT_LABELS, SUCCESS_PERCENTILE
from app.similarity.vectors import MIN_MINUTES as STYLE_MIN_MINUTES

NEUTRAL_NOTE = f"scored neutral ({NEUTRAL:g})"


def ordinal(n: float) -> str:
    n = round(n)
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def eur(value: int) -> str:
    """Transfermarkt style, like the web app's formatMarketValue."""
    return f"€{value / 1e6:.1f}m" if value >= 1_000_000 else f"€{value / 1e3:.0f}k"


def day(d) -> str:
    return f"{d.day} {d:%b %Y}"


def slot_name(slot: str | None) -> str:
    return SLOT_LABELS[slot].lower() if slot else "unknown"


def position_fit(comp: dict, label: str) -> str:
    raw = comp["raw"]
    if raw["is_main"]:
        return f"Main position is {label}."
    return (
        f"Plays {label} as another position (main: {slot_name(raw['main_slot'])}), "
        f"so fit is {OTHER_POSITION_FIT:g}."
    )


def performance(comp: dict, label: str, club: str) -> str:
    raw = comp["raw"]
    if raw["candidate"] is None:
        return f"No per-90 metric to measure in this position: {NEUTRAL_NOTE}."
    mine = f"{ordinal(raw['candidate'])} percentile per 90 among league {label} players"
    if raw["incumbent_level"] is None:
        return f"{mine}; {club} has no measured {label} player, so scored on the percentile alone."
    gap = round(raw["candidate"] - raw["incumbent_level"])
    return (
        f"{mine}, against {club}'s {label} players at the {ordinal(raw['incumbent_level'])}: "
        f"{gap:+d} points."
    )


def style(comp: dict, club: str) -> str:
    if comp["missing"] == "no_successful_player":
        return (
            f"{club} has no player who meets the style bar ({ordinal(SUCCESS_PERCENTILE)} "
            f"percentile in their own position with half the club's minutes): {NEUTRAL_NOTE}."
        )
    if comp["missing"] == "no_style_vector":
        return (
            f"No style profile (needs {STYLE_MIN_MINUTES:,} league minutes over two seasons): "
            f"{NEUTRAL_NOTE}."
        )
    if comp["missing"] == "no_comparable_style":
        return (
            f"Plays in a different position group from the players {club} does well with: "
            f"{NEUTRAL_NOTE}."
        )
    best = comp["raw"]["compared_with"][0]
    more = len(comp["raw"]["compared_with"]) - 1
    return (
        f"Closest in style to {best['name']} ({slot_name(best['main_slot'])}), whom {club} "
        f"does well with: similarity {best['similarity']:g} of 100"
        + (f" (best of {more + 1} compared)." if more else ".")
    )


def age_fit(comp: dict) -> str:
    age = comp["raw"]["age"]
    a, b, c, d = comp["raw"]["bounds"]
    if age is None:
        return f"Age unknown: {NEUTRAL_NOTE}."
    if age <= a:
        return f"Age {age}: {a} or younger, so no fit yet."
    if age < b:
        return f"Age {age}: rising towards the {b}–{c} range."
    if age <= c:
        return f"Age {age}: inside the {b}–{c} range."
    if age < d:
        return f"Age {age}: past {c}; fit falls to 0 at {d}."
    return f"Age {age}: {d} or older, so no fit."


def value_gap(comp: dict) -> str:
    raw = comp["raw"]
    if comp["missing"]:
        return f"No model estimate (needs 270+ league minutes last season): {NEUTRAL_NOTE}."
    change = raw["predicted_value_eur"] / raw["current_value_eur"] - 1
    if abs(change) < 0.005:
        verdict = "in line"
    else:
        verdict = f"{abs(change):.0%} {'above' if change > 0 else 'below'}"
    return (
        f"Model estimate {eur(raw['predicted_value_eur'])} against Transfermarkt "
        f"{eur(raw['current_value_eur'])} ({day(raw['current_valued_on'])}): {verdict}."
    )


def tactical_fit(comp: dict, club: str) -> str:
    missing = comp["missing"]
    if missing == "no_successful_player":
        return (
            f"{club} has no player who meets the style bar ({ordinal(SUCCESS_PERCENTILE)} "
            f"percentile in their own position with half the club's minutes): {NEUTRAL_NOTE}."
        )
    if missing == "no_archetype":
        return f"No playstyle archetype (no style profile): {NEUTRAL_NOTE}."
    if missing == "no_archetypes":
        return f"No archetypes for this position group (its fit failed the checks): {NEUTRAL_NOTE}."
    if missing == "no_comparable_archetype":
        return (
            f"None of the players {club} does well with here has an archetype in this "
            f"position group: {NEUTRAL_NOTE}."
        )
    raw = comp["raw"]
    mine = raw["candidate"]
    total = sum(r["minutes"] for r in raw["club_mix"])
    same = next((r["minutes"] for r in raw["club_mix"] if r["lineage_id"] == mine["lineage_id"]), 0)
    return (
        f"Plays as {mine['name']}: {same:,} of the {total:,} minutes {club} gets from the "
        f"players it does well with here come from that archetype."
    )


def explain(comps: dict, slot: str, club: str) -> None:
    """Add a `reason` to every component, in place."""
    label = SLOT_LABELS[slot].lower()
    comps["position_fit"]["reason"] = position_fit(comps["position_fit"], label)
    comps["performance"]["reason"] = performance(comps["performance"], label, club)
    comps["style"]["reason"] = style(comps["style"], club)
    comps["age_fit"]["reason"] = age_fit(comps["age_fit"])
    comps["value_gap"]["reason"] = value_gap(comps["value_gap"])
    if "tactical_fit" in comps:  # only when config.TACTICAL_FIT_ENABLED
        comps["tactical_fit"]["reason"] = tactical_fit(comps["tactical_fit"], club)


def ranking_notes(ranked: list[dict]) -> None:
    """Add `ranking_note` to every candidate: the gap to the one above, or
    which tie-break placed them (score, performance, minutes, player id)."""
    for i, r in enumerate(ranked):
        if i == 0:
            if len(ranked) > 1:
                nxt = ranked[1]
                gap = r["score"] - nxt["score"]
                r["ranking_note"] = (
                    f"{gap:.3f} ahead of #2 {nxt['name']}."
                    if gap
                    else f"Level with #2 {nxt['name']} on score; {tie_break(r, nxt, 'above')}"
                )
            else:
                r["ranking_note"] = None
            continue
        prev = ranked[i - 1]
        gap = prev["score"] - r["score"]
        above = f"#{prev['rank']} {prev['name']}"
        r["ranking_note"] = (
            f"{gap:.3f} behind {above}."
            if gap
            else f"Level with {above} on score; {tie_break(r, prev, 'below')}"
        )


def tie_break(r: dict, other: dict, side: str) -> str:
    mine = r["components"]["performance"]["score"]
    theirs = other["components"]["performance"]["score"]
    if mine != theirs:
        return f"placed {side} on performance ({mine:.2f} against {theirs:.2f})."
    if r["minutes"] != other["minutes"]:
        return f"placed {side} on minutes ({r['minutes']:,} against {other['minutes']:,})."
    return f"placed {side} by player id ({r['player_id']} against {other['player_id']})."
