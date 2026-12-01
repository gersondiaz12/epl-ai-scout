"""Squad needs: how weak each of a club's 10 slots is. Deterministic; every
score is a formula in app.engines.components over the raw numbers reported
beside it, weighted by config.NEED_WEIGHTS.

For club C, slot S ("slot players": C's current players whose main position
is S; minutes are this season's league minutes at C):
- depth: cover = players with league minutes this season (every squad
  player for DEPTH_COUNTS_UNUSED slots: goalkeepers), main position S
  counting 1 and S as another position 0.5; score = (required - cover) /
  required, clipped to [0, 1].
- age: share of slot minutes played by slot players aged OLD_AGE+ at as_of
  (OLD_AGE_BY_SLOT overrides it per slot: 34 for goalkeepers)
  (headcount share when the slot has no minutes). Unknown ages are left out
  and counted.
- concentration: the top slot player's share of slot minutes, as a
  percentile among every club's top share in S (ties half), / 100. A slot
  with no minutes at all is 1.0. Not scored for CONCENTRATION_NOT_SCORED
  slots (goalkeepers): score None, weight 0.
- contract: share of slot minutes held by slot players whose contract ends
  within CONTRACT_HORIZON_DAYS of as_of (headcount share when no minutes).
  Unknown contracts are left out and counted.
- incumbent_quality: 1 - (season-minutes-weighted mean slot performance of
  the slot players with a measured performance) / 100.
A component whose data is missing scores NEUTRAL and says why ("missing").
Need score = weighted mean. Ties: score descending, then SLOTS order.
"""

from collections import Counter
from datetime import date, timedelta

from app.engines import components as c
from app.engines.config import (
    CONCENTRATION_NOT_SCORED,
    CONFIG_VERSION,
    CONTRACT_HORIZON_DAYS,
    DEPTH_COUNTS_UNUSED,
    METRIC_LABELS,
    NEED_WEIGHTS,
    NEUTRAL,
    OLD_AGE,
    OLD_AGE_BY_SLOT,
    OTHER_POSITION_COVER,
    PERFORMANCE_MIN_MINUTES,
    REQUIRED_DEPTH,
    SLOT_LABELS,
    SLOT_METRICS,
    SLOTS,
)
from app.engines.inputs import League, PlayerIn
from app.engines.performance import Performance, slot_performance
from app.queries import age_on

GROUP_LABELS = {"GK": "goalkeeper", "DEF": "defender", "MID": "midfield", "FWD": "forward"}


def pct(x: float) -> str:
    return f"{round(x * 100)}%"


def ordinal(n: float) -> str:
    n = round(n)
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def day(d: date) -> str:
    return f"{d.day} {d:%b %Y}"


def plural(n: float, word: str) -> str:
    shown = f"{n:g}"
    return f"{shown} {word}" if n == 1 else f"{shown} {word}s"


def minutes_share_or_headcount(
    players: list[PlayerIn], flagged: set[int]
) -> tuple[float, dict] | None:
    """Share of the players' minutes held by `flagged` players; by headcount
    when they have no minutes. None when there are no players."""
    if not players:
        return None
    total = sum(p.minutes_at_club for p in players)
    if total > 0:
        part = sum(p.minutes_at_club for p in players if p.player_id in flagged)
        return c.share(part, total), {"basis": "minutes", "part": part, "of": total}
    part = sum(1 for p in players if p.player_id in flagged)
    return c.share(part, len(players)), {"basis": "headcount", "part": part, "of": len(players)}


def club_needs(league: League, club_id: int, as_of: date) -> dict:
    squad = [p for p in league.players if p.club_id == club_id]
    unslotted = Counter(p.group for p in squad if p.main_slot is None)
    needs = []
    for slot in SLOTS:
        needs.append(slot_need(league, squad, club_id, slot, as_of, slot_performance(league, slot)))
    needs.sort(key=lambda n: (-n["score"], SLOTS.index(n["slot"])))
    for i, n in enumerate(needs, 1):
        n["rank"] = i
    slug, name = league.clubs[club_id]
    return {
        "club": {"slug": slug, "name": name},
        "as_of": as_of,
        "season": league.season,
        "config_version": CONFIG_VERSION,
        "weights": NEED_WEIGHTS,
        "inputs": {
            "positions_captured_on": league.positions_captured_on,
            "contracts_captured_on": league.contracts_captured_on,
        },
        "unslotted": dict(sorted(unslotted.items())),
        "needs": needs,
    }


def slot_need(
    league: League,
    squad: list[PlayerIn],
    club_id: int,
    slot: str,
    as_of: date,
    perf: dict[int, Performance],
) -> dict:
    label = SLOT_LABELS[slot].lower()
    slot_players = sorted(
        (p for p in squad if p.main_slot == slot), key=lambda p: (-p.minutes_at_club, p.player_id)
    )
    comps: dict[str, dict] = {}
    facts: dict[str, str] = {}

    # Depth
    required = REQUIRED_DEPTH[slot]
    cover_rows = []
    count_unused = slot in DEPTH_COUNTS_UNUSED
    for p in squad:
        if p.season_minutes <= 0 and not count_unused:
            continue
        if p.main_slot == slot:
            cover_rows.append({"player_id": p.player_id, "name": p.name, "cover": 1.0})
        elif slot in p.other_slots:
            cover_rows.append(
                {"player_id": p.player_id, "name": p.name, "cover": OTHER_POSITION_COVER}
            )
    cover_rows.sort(key=lambda r: (-r["cover"], r["player_id"]))
    cover = sum(r["cover"] for r in cover_rows)
    unused = sum(1 for p in slot_players if p.season_minutes <= 0)
    comps["depth"] = {
        "score": c.depth(cover, required),
        "raw": {
            "cover": cover,
            "required": required,
            "players": cover_rows,
            "slot_players_without_minutes": unused,
            "counts_players_without_minutes": count_unused,
        },
    }
    names = ", ".join(
        r["name"] + ("" if r["cover"] == 1 else f" (also plays {label})") for r in cover_rows
    )
    facts["depth"] = (
        f"{plural(cover, 'player')} {'covers' if cover == 1 else 'cover'} {label}, "
        f"{required} needed"
        + (f": {names}" if names else "")
        + (
            f" ({unused} without league minutes this season)"
            if unused and count_unused
            else f"; {plural(unused, 'other')} without league minutes"
            if unused
            else ""
        )
    )

    # Age
    ages = {p.player_id: age_on(p.birth_date, as_of) for p in slot_players}
    known_age = [p for p in slot_players if ages[p.player_id] is not None]
    old_age = OLD_AGE_BY_SLOT.get(slot, OLD_AGE)
    old = {p.player_id for p in known_age if ages[p.player_id] >= old_age}
    old_rows = [
        {"player_id": p.player_id, "name": p.name, "age": ages[p.player_id],
         "minutes": p.minutes_at_club}
        for p in known_age if p.player_id in old
    ]  # fmt: skip
    unknown_age = len(slot_players) - len(known_age)
    result = minutes_share_or_headcount(known_age, old)
    raw = {"count_old": len(old), "slot_players": len(slot_players), "old_age": old_age,
           "players": old_rows, "unknown_age": unknown_age}  # fmt: skip
    if result is None and slot_players:
        comps["age"] = {"score": NEUTRAL, "missing": "no_known_ages", "raw": raw}
        facts["age"] = f"Ages unknown for all {len(slot_players)} {label} players"
    else:
        score, basis = result if result else (0.0, {"basis": "minutes", "part": 0, "of": 0})
        comps["age"] = {"score": score, "raw": {**raw, **basis}}
        if old:
            who = ", ".join(f"{r['name']} {r['age']}" for r in old_rows)
            held = (
                f"holding {pct(score)} of {label} minutes"
                if basis["basis"] == "minutes"
                else "none has league minutes"
            )
            facts["age"] = (
                f"{len(old)} of {len(slot_players)} {label} players "
                f"{'is' if len(old) == 1 else 'are'} {old_age}+ ({who}), {held}"
            )
        else:
            facts["age"] = f"No {label} player is {old_age}+"
        if unknown_age:
            facts["age"] += f" ({unknown_age} age unknown)"

    # Concentration
    slot_minutes = sum(p.minutes_at_club for p in slot_players)
    # Every club's top share in the slot (this club included: it's a percentile
    # within the league); the finding compares with the other clubs.
    shares_by_club = {}
    for other in sorted(league.clubs):
        mins = [
            q.minutes_at_club for q in league.players if q.club_id == other and q.main_slot == slot
        ]
        if sum(mins) > 0:
            shares_by_club[other] = max(mins) / sum(mins)
    league_shares = list(shares_by_club.values())
    others = [v for k, v in shares_by_club.items() if k != club_id]
    if slot in CONCENTRATION_NOT_SCORED:
        top = slot_players[0] if slot_minutes > 0 else None
        comps["concentration"] = {
            "score": None,
            "weight": 0.0,
            "raw": {
                "top_player_id": top.player_id if top else None,
                "top_minutes": top.minutes_at_club if top else 0,
                "slot_minutes": slot_minutes,
                "not_scored_for": list(CONCENTRATION_NOT_SCORED),
            },
        }
        facts["concentration"] = f"Not scored for {label}: one plays every minute by design" + (
            f" ({top.name}, {pct(top.minutes_at_club / slot_minutes)})" if top else ""
        )
    elif slot_minutes > 0:
        top = slot_players[0]
        top_share = top.minutes_at_club / slot_minutes
        less = sum(1 for s in others if s < top_share)
        comps["concentration"] = {
            "score": c.concentration(top_share, league_shares),
            "raw": {
                "top_player_id": top.player_id,
                "top_player": top.name,
                "top_minutes": top.minutes_at_club,
                "slot_minutes": slot_minutes,
                "top_share": round(top_share, 4),
                "other_clubs_less_concentrated": less,
                "other_clubs_compared": len(others),
            },
        }
        facts["concentration"] = (
            f"{pct(top_share)} of {label} minutes held by one player ({top.name}); "
            f"more concentrated than at {less} of the {len(others)} other clubs"
        )
    else:
        comps["concentration"] = {
            "score": 1.0,
            "raw": {"slot_minutes": 0, "other_clubs_compared": len(others)},
        }
        facts["concentration"] = f"No league minutes at {label} this season"

    # Contract
    horizon = as_of + timedelta(days=CONTRACT_HORIZON_DAYS)
    known_contract = [p for p in slot_players if p.contract_expires is not None]
    expiring = {p.player_id for p in known_contract if p.contract_expires <= horizon}
    exp_rows = [
        {"player_id": p.player_id, "name": p.name, "expires_on": p.contract_expires,
         "minutes": p.minutes_at_club}
        for p in known_contract if p.player_id in expiring
    ]  # fmt: skip
    unknown_contract = len(slot_players) - len(known_contract)
    result = minutes_share_or_headcount(known_contract, expiring)
    raw = {"horizon": horizon, "players": exp_rows, "unknown_contract": unknown_contract}
    if result is None and slot_players:
        comps["contract"] = {"score": NEUTRAL, "missing": "no_known_contracts", "raw": raw}
        facts["contract"] = f"Contracts unknown for all {len(slot_players)} {label} players"
    else:
        score, basis = result if result else (0.0, {"basis": "minutes", "part": 0, "of": 0})
        comps["contract"] = {"score": score, "raw": {**raw, **basis}}
        if expiring:
            who = ", ".join(f"{r['name']} ({day(r['expires_on'])})" for r in exp_rows)
            held = (
                f"{pct(score)} of {label} minutes"
                if basis["basis"] == "minutes"
                else "no league minutes yet"
            )
            facts["contract"] = f"Contract expiring within 12 months: {who}, {held}"
        else:
            facts["contract"] = f"No {label} contract expires within 12 months"
        if unknown_contract:
            facts["contract"] += f" ({unknown_contract} contract unknown)"

    # Incumbent quality
    measured = [p for p in slot_players if perf[p.player_id].score is not None]
    inc_rows = [
        {"player_id": p.player_id, "name": p.name, "season_minutes": p.season_minutes,
         "performance": perf[p.player_id].score, "metrics": perf[p.player_id].metrics}
        for p in measured
    ]  # fmt: skip
    pool = next(iter(perf.values()), None)
    pool_raw = {"pool": pool.pool if pool else slot, "pool_size": pool.pool_size if pool else 0}
    if measured:
        weight = sum(p.season_minutes for p in measured)
        level = sum(p.season_minutes * perf[p.player_id].score for p in measured) / weight
        comps["incumbent_quality"] = {
            "score": c.incumbent_quality(level),
            "raw": {"incumbent_level": round(level, 1), **pool_raw, "players": inc_rows,
                    "metrics": [METRIC_LABELS[m] for m in perf_metrics(slot)]},
        }  # fmt: skip
        who = ", ".join(
            f"{r['name']} {ordinal(r['performance'])}, {r['season_minutes']:,} mins"
            for r in inc_rows
        )
        facts["incumbent_quality"] = (
            f"Incumbents average the {ordinal(level)} percentile among league "
            f"{label if pool_raw['pool'] == slot else GROUP_LABELS[pool_raw['pool']]} players on "
            f"{', '.join(METRIC_LABELS[m] for m in perf_metrics(slot))} per 90 ({who})"
        )
    else:
        comps["incumbent_quality"] = {
            "score": NEUTRAL,
            "missing": "no_measured_incumbent",
            "raw": {"incumbent_level": None, **pool_raw, "players": []},
        }
        facts["incumbent_quality"] = (
            f"No {label} player has {PERFORMANCE_MIN_MINUTES}+ league minutes to measure"
        )

    for name, comp in comps.items():
        comp.setdefault("weight", NEED_WEIGHTS[name])
        comp.setdefault("missing", None)
        comp["finding"] = facts[name]
    score = c.combine(
        {k: v["score"] for k, v in comps.items()}, {k: v["weight"] for k, v in comps.items()}
    )
    # Findings, biggest contribution to the score first (ties: component order).
    order = list(NEED_WEIGHTS)

    def contribution(k: str) -> tuple[float, int]:
        return (-(comps[k]["score"] or 0.0) * comps[k]["weight"], order.index(k))

    findings = [comps[k]["finding"] for k in sorted(order, key=contribution)]
    return {
        "slot": slot,
        "label": SLOT_LABELS[slot],
        "score": score,
        "severity": c.severity(score),
        "findings": findings,
        "components": comps,
    }


def perf_metrics(slot: str) -> list[str]:
    return [m for m, _ in SLOT_METRICS[slot]]
