"""Target ranking: for one of a club's needs (a slot), the league players who
fit best. Deterministic; every component is a formula in
app.engines.components over the raw numbers reported beside it, weighted by
config.target_weights() (TARGET_WEIGHTS unless tactical fit is on).

Candidates for club C, slot S: current league players at other clubs whose
main position is S or who list S as another position, with at least
CANDIDATE_MIN_MINUTES this season. Everyone else who plays S is counted by
reason (own_club, under_minutes); no player of club C is ever a candidate.

- position_fit: 1 for main position S, OTHER_POSITION_FIT for an other one.
- performance: the candidate's slot performance P (mean per-90 percentile on
  S's metrics, in S's pool) against the club's incumbent level I (as in the
  needs engine): 0.5 + (P - I) / 100, clipped; P / 100 with no incumbent.
- style: the best similarity (app.similarity score, 0-100) between the
  candidate and a player the club "succeeds with" in S, / 100. "Succeeds
  with": a player of club C with a style vector, a performance of at least
  SUCCESS_PERCENTILE on their own main position's metrics (in that
  position's pool), and at least SUCCESS_MINUTES_SHARE of C's league match
  minutes this season;
  taken from C's players in slot S, or from S's FPL group when C has none in
  S. Only vectors in the same FPL group are comparable.
- age_fit: piecewise linear over AGE_FIT, on the age at as_of.
- value_gap: 0.5 + bargain_log / (2 * VALUE_GAP_SATURATION), clipped, from the
  active VALUATION_VARIANT model's stored prediction.
- tactical_fit (only when config.TACTICAL_FIT_ENABLED): of the minutes at the
  club of the players it succeeds with (as for style) who have an archetype
  in the candidate's group, the share played by the candidate's archetype.
  Archetypes come from the active fit (app.similarity.archetypes). Off, the
  component doesn't exist and everything is exactly as before.
A component whose data is missing scores NEUTRAL and says why ("missing").
Score = weighted mean. Ties: score, then performance, then minutes this
season (all descending), then player id.
"""

from collections import Counter
from datetime import date
from math import dist

from app.engines import components as c
from app.engines import config
from app.engines.config import (
    AGE_FIT,
    CANDIDATE_MIN_MINUTES,
    CONFIG_VERSION,
    DECIMALS,
    NEUTRAL,
    OTHER_POSITION_FIT,
    SLOT_GROUP,
    SLOT_LABELS,
    SUCCESS_MINUTES_SHARE,
    SUCCESS_PERCENTILE,
    VALUE_GAP_SATURATION,
)
from app.engines.inputs import League, PlayerIn
from app.engines.needs import club_needs
from app.engines.performance import incumbent_level, slot_performance
from app.engines.reasons import explain, ranking_notes
from app.queries import age_on
from app.similarity.vectors import similarity


def successful_players(league: League, club_id: int, slot: str) -> tuple[list[dict], str]:
    """The club's players it "succeeds with" for `slot`, and the basis used
    ("slot", "group" or "none"). Each player is judged on their own main
    position's metrics and pool, not the need's: a centre-back on centre-back
    metrics even when the need is left-back."""
    match_minutes = league.club_match_minutes.get(club_id, 0)
    squad = [p for p in league.players if p.club_id == club_id and p.main_slot is not None]
    own: dict[int, float | None] = {}
    for main in sorted({p.main_slot for p in squad}):
        mine = {p.player_id for p in squad if p.main_slot == main}
        own.update({pid: perf.score for pid, perf in slot_performance(league, main, mine).items()})
    for basis, pool in (
        ("slot", [p for p in squad if p.main_slot == slot]),
        ("group", [p for p in squad if p.group == SLOT_GROUP[slot]]),
    ):
        found = [
            {
                "player_id": p.player_id,
                "name": p.name,
                "main_slot": p.main_slot,
                "performance": own[p.player_id],  # on the metrics of main_slot
                "minutes_at_club": p.minutes_at_club,
            }
            for p in sorted(pool, key=lambda p: p.player_id)
            if p.player_id in league.style
            and own[p.player_id] is not None
            and own[p.player_id] >= SUCCESS_PERCENTILE
            and match_minutes > 0
            and p.minutes_at_club >= SUCCESS_MINUTES_SHARE * match_minutes
        ]
        if found:
            return found, basis
    return [], "none"


def style_component(league: League, cand: PlayerIn, successful: list[dict]) -> dict:
    raw = {"build_id": league.style_build_id, "compared_with": []}
    if not successful:
        return {"score": NEUTRAL, "missing": "no_successful_player", "raw": raw}
    mine = league.style.get(cand.player_id)
    if mine is None:
        return {"score": NEUTRAL, "missing": "no_style_vector", "raw": raw}
    rows = []
    for s in successful:
        theirs = league.style[s["player_id"]]
        if theirs.group != mine.group:
            continue
        pool = [
            dist(theirs.embedding, v.embedding)
            for pid, v in sorted(league.style.items())
            if pid != s["player_id"] and v.group == theirs.group
        ]
        d = dist(theirs.embedding, mine.embedding)
        rows.append(
            {
                "player_id": s["player_id"],
                "name": s["name"],
                "main_slot": s["main_slot"],
                "distance": round(d, 4),
                "similarity": round(similarity(d, pool), 1),
                "pool_size": len(pool),
            }
        )
    if not rows:
        return {"score": NEUTRAL, "missing": "no_comparable_style", "raw": raw}
    rows.sort(key=lambda r: (-r["similarity"], r["player_id"]))
    raw["compared_with"] = rows
    return {"score": c.style([r["similarity"] for r in rows]), "missing": None, "raw": raw}


def tactical_fit_component(league: League, cand: PlayerIn, successful: list[dict]) -> dict:
    raw: dict = {"fit_id": league.archetype_fit_id, "candidate": None, "club_mix": []}
    if not successful:
        return {"score": NEUTRAL, "missing": "no_successful_player", "raw": raw}
    mine = league.archetypes.get(cand.player_id)
    if mine is None:
        group = league.style[cand.player_id].group if cand.player_id in league.style else None
        missing = (
            "no_archetypes"
            if group is not None and group not in league.archetype_groups
            else "no_archetype"
        )
        return {"score": NEUTRAL, "missing": missing, "raw": raw}
    raw["candidate"] = {"lineage_id": mine.lineage_id, "name": mine.name, "distance": mine.distance}
    mix: dict[int, dict] = {}
    for s in successful:
        theirs = league.archetypes.get(s["player_id"])
        if theirs is None or theirs.group != mine.group:
            continue
        row = mix.setdefault(
            theirs.lineage_id,
            {"lineage_id": theirs.lineage_id, "name": theirs.name, "minutes": 0, "players": []},
        )
        row["minutes"] += s["minutes_at_club"]
        row["players"].append(s["player_id"])
    if not mix:
        return {"score": NEUTRAL, "missing": "no_comparable_archetype", "raw": raw}
    raw["club_mix"] = sorted(mix.values(), key=lambda r: (-r["minutes"], r["lineage_id"]))
    same = mix.get(mine.lineage_id, {"minutes": 0})["minutes"]
    total = sum(r["minutes"] for r in mix.values())
    return {"score": c.tactical_fit(same, total), "missing": None, "raw": raw}


def club_targets(
    league: League, club_id: int, slot: str, as_of: date, limit: int | None = None
) -> dict:
    squad = [p for p in league.players if p.club_id == club_id]
    slot_players = [p for p in squad if p.main_slot == slot]
    incumbent = incumbent_level(slot_players, slot_performance(league, slot))
    successful, basis = successful_players(league, club_id, slot)

    excluded: Counter = Counter()
    candidates = []
    for p in league.players:
        if p.main_slot != slot and slot not in p.other_slots:
            continue
        if p.club_id == club_id:
            excluded["own_club"] += 1
        elif p.season_minutes < CANDIDATE_MIN_MINUTES:
            excluded[f"under_{CANDIDATE_MIN_MINUTES}_minutes"] += 1
        else:
            candidates.append(p)
    perf = slot_performance(league, slot, {p.player_id for p in candidates})
    weights = config.target_weights()
    tactical = config.TACTICAL_FIT_ENABLED

    ranked = []
    for p in candidates:
        comps: dict[str, dict] = {}
        main = p.main_slot == slot
        comps["position_fit"] = {
            "score": c.position_fit(main, OTHER_POSITION_FIT),
            "raw": {"main_slot": p.main_slot, "other_slots": list(p.other_slots), "is_main": main},
        }
        pf = perf[p.player_id]
        perf_raw = {
            "candidate": pf.score,
            "incumbent_level": None if incumbent is None else round(incumbent, 1),
            "metrics": pf.metrics,
            "pool": pf.pool,
            "pool_size": pf.pool_size,
        }
        if pf.score is None:
            comps["performance"] = {
                "score": NEUTRAL, "missing": "no_measured_performance", "raw": perf_raw,
            }  # fmt: skip
        else:
            comps["performance"] = {
                "score": c.performance_vs(pf.score, perf_raw["incumbent_level"]),
                "missing": None if incumbent is not None else "no_measured_incumbent",
                "raw": perf_raw,
            }
        comps["style"] = style_component(league, p, successful)
        if tactical:
            comps["tactical_fit"] = tactical_fit_component(league, p, successful)
        age = age_on(p.birth_date, as_of)
        comps["age_fit"] = (
            {"score": NEUTRAL, "missing": "unknown_age", "raw": {"age": None, "bounds": AGE_FIT}}
            if age is None
            else {"score": c.age_fit(age, AGE_FIT), "raw": {"age": age, "bounds": AGE_FIT}}
        )
        v = league.valuations.get(p.player_id)
        if v is None:
            comps["value_gap"] = {"score": NEUTRAL, "missing": "no_valuation", "raw": {}}
        else:
            comps["value_gap"] = {
                "score": c.value_gap(v.bargain_log, VALUE_GAP_SATURATION),
                "raw": {
                    "model_version": v.model_version,
                    "predicted_value_eur": v.predicted_value_eur,
                    "current_value_eur": v.current_value_eur,
                    "current_valued_on": v.current_valued_on,
                    "bargain_log": round(v.bargain_log, DECIMALS),
                    "saturation": round(VALUE_GAP_SATURATION, DECIMALS),
                },
            }
        total_weight = sum(weights.values())
        for name, comp in comps.items():
            comp["weight"] = weights[name]
            comp.setdefault("missing", None)
            # Its share of the score: the contributions add up to it.
            comp["contribution"] = c.rounded(comp["weight"] * comp["score"] / total_weight)
        explain(comps, slot, league.clubs[club_id][1])
        score = c.combine({k: v["score"] for k, v in comps.items()}, weights)
        slug, club_name = league.clubs[p.club_id]
        ranked.append(
            {
                "player_id": p.player_id,
                "name": p.name,
                "club": {"slug": slug, "name": club_name},
                "age": age,
                "minutes": p.season_minutes,
                "score": score,
                "components": comps,
            }
        )
    ranked.sort(
        key=lambda r: (
            -r["score"],
            -r["components"]["performance"]["score"],
            -r["minutes"],
            r["player_id"],
        )
    )
    for i, r in enumerate(ranked, 1):
        r["rank"] = i
    ranking_notes(ranked)

    need = next(n for n in club_needs(league, club_id, as_of)["needs"] if n["slot"] == slot)
    slug, name = league.clubs[club_id]
    valuation_versions = sorted({v.model_version for v in league.valuations.values()})
    return {
        "club": {"slug": slug, "name": name},
        "slot": slot,
        "label": SLOT_LABELS[slot],
        "as_of": as_of,
        "season": league.season,
        "config_version": CONFIG_VERSION,
        "weights": weights,
        "need": {"rank": need["rank"], "score": need["score"], "severity": need["severity"]},
        "inputs": {
            "positions_captured_on": league.positions_captured_on,
            "style_build_id": league.style_build_id,
            "valuation_model_version": valuation_versions[0] if valuation_versions else None,
            "club_match_minutes": league.club_match_minutes.get(club_id, 0),
            **({"archetype_fit_id": league.archetype_fit_id} if tactical else {}),
        },
        "incumbent_level": None if incumbent is None else round(incumbent, 1),
        "successful_players": {"basis": basis, "players": successful},
        "excluded": dict(sorted(excluded.items())),
        "candidates_total": len(ranked),
        "candidates": ranked[:limit] if limit else ranked,
    }
