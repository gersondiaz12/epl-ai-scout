"""Check that style neighbours make football sense. Read-only; never on a web request.

    uv run python -m app.similarity.evaluate

1. Role agreement: Transfermarkt's detailed position (centre-back, full-back,
   defensive/central/attacking midfield, winger, striker), read from the
   latest cached profiles, is an independent label, never a feature. For each
   player in the current build: the share of their 5 nearest neighbours with
   the same role, against the share expected from random players of the same
   FPL group (lift = observed / expected). Also for an attacking-only vector
   (xG, xA), to show what the defensive counts add. Bar: lift >= 1.5 for DEF
   and MID; FWD is reported only (small pool, mostly strikers).
2. Stability: vectors from the previous season alone (>= 900 minutes) and the
   current season alone (>= 600 minutes), each normalised within its own
   season. For players in both, the rank of their own current-season vector
   among same-group current vectors, nearest to their previous-season one.
   Expected: median in the top 10% of the pool.
"""

import json
from collections import defaultdict
from statistics import median

import numpy as np
from sqlalchemy import select

from app.db import SessionLocal
from app.ingest.transfermarkt_profiles import CACHE_ROOT
from app.models import (
    PlayerSeasonStats,
    PlayerSeasonTotals,
    PlayerSourceId,
    PlayerStyleVector,
    Season,
    StyleVectorVersion,
)
from app.similarity.vectors import METRICS, WEIGHTS, PlayerInput, per90s, reference, zscores
from app.valuation.features import previous_label

K = 5
ROLES = {
    "Centre-Back": "centre-back",
    "Left-Back": "full-back",
    "Right-Back": "full-back",
    "Defensive Midfield": "defensive midfield",
    "Central Midfield": "central midfield",
    "Attacking Midfield": "attacking midfield",
    "Left Winger": "winger",
    "Right Winger": "winger",
    "Right Midfield": "winger",
    "Left Midfield": "winger",
    "Centre-Forward": "striker",
    "Second Striker": "striker",
}
BAR = {"DEF": 1.5, "MID": 1.5}
ATTACKING = [METRICS.index("xg"), METRICS.index("xa")]


def tm_roles(session) -> dict[int, str]:
    """Our player id -> role, from the latest complete profiles cache."""
    days = sorted(p for p in CACHE_ROOT.iterdir() if (p / "manifest.json").exists())
    if not days:
        return {}
    folder = days[-1] / "profiles"
    ids = {
        s.external_id: s.player_id
        for s in session.scalars(
            select(PlayerSourceId).where(PlayerSourceId.source == "transfermarkt")
        )
    }
    out = {}
    for f in folder.glob("*.json"):
        main = (json.loads(f.read_text(encoding="utf-8")).get("position") or {}).get("main")
        if f.stem in ids and main in ROLES:
            out[ids[f.stem]] = ROLES[main]
    return out


def nearest(vectors: np.ndarray, i: int, k: int) -> list[int]:
    d = np.sqrt(((vectors - vectors[i]) ** 2).sum(axis=1))
    d[i] = np.inf
    return [int(j) for j in np.lexsort((np.arange(len(d)), d))[:k]]


def role_agreement(groups: dict[str, list[PlayerStyleVector]], roles: dict[int, str]) -> dict:
    out = {}
    for pos, vs in sorted(groups.items()):
        vs = [v for v in vs if v.player_id in roles]
        labels = [roles[v.player_id] for v in vs]
        full = np.array([list(v.embedding) for v in vs])
        shares = [
            sum(1 for j, lab in enumerate(labels) if j != i and lab == labels[i])
            / (len(labels) - 1)
            for i in range(len(labels))
        ]
        expected = sum(shares) / len(shares)  # mean, like the observed share
        row = {"n": len(vs), "expected": round(expected, 3)}
        for name, matrix in (("full", full), ("attacking_only", full[:, ATTACKING])):
            obs = [
                sum(labels[j] == labels[i] for j in nearest(matrix, i, K)) / K
                for i in range(len(vs))
            ]
            share = sum(obs) / len(obs)
            row[name] = {"same_role": round(share, 3), "lift": round(share / expected, 2)}
        row["bar"] = BAR.get(pos)
        row["passes"] = None if pos not in BAR else row["full"]["lift"] >= BAR[pos]
        out[pos] = row
    return out


def season_vectors(inputs: list[PlayerInput], min_minutes: int) -> dict[str, dict[int, list]]:
    groups: dict[str, list[PlayerInput]] = defaultdict(list)
    for p in inputs:
        if p.position != "GK" and p.minutes_window >= min_minutes:
            groups[p.position].append(p)
    out = {}
    for pos, group in groups.items():
        ref = reference([per90s(p) for p in group])
        out[pos] = {p.player_id: zscores(per90s(p), ref, WEIGHTS[pos]) for p in group}
    return out


def season_inputs(
    session, positions: dict[int, str]
) -> tuple[list[PlayerInput], list[PlayerInput]]:
    """Each player's previous-season totals and current-season totals, as
    separate inputs (no null counts), by their current FPL group."""
    current = session.scalar(select(Season).where(Season.is_current))
    prev_label = previous_label(current.label)
    prev_inputs, cur_totals = [], defaultdict(lambda: defaultdict(int))
    for t in session.scalars(
        select(PlayerSeasonTotals).join(Season).where(Season.label == prev_label)
    ):
        if t.player_id in positions and all(getattr(t, m) is not None for m in METRICS):
            prev_inputs.append(
                PlayerInput(
                    t.player_id, positions[t.player_id], t.minutes, 0,
                    {m: getattr(t, m) for m in METRICS},
                )
            )  # fmt: skip
    for r in session.scalars(
        select(PlayerSeasonStats).where(PlayerSeasonStats.season_id == current.id)
    ):
        if all(getattr(r, m) is not None for m in METRICS):
            for m in (*METRICS, "minutes"):
                cur_totals[r.player_id][m] += getattr(r, m)
    cur_inputs = [
        PlayerInput(pid, positions[pid], t["minutes"], t["minutes"], {m: t[m] for m in METRICS})
        for pid, t in cur_totals.items()
        if pid in positions
    ]
    return prev_inputs, cur_inputs


def current_positions(session) -> dict[int, str]:
    """Player id -> current FPL group (the current-club row wins)."""
    return {
        r.player_id: r.position.value
        for r in session.scalars(
            select(PlayerSeasonStats)
            .join(Season)
            .where(Season.is_current)
            .order_by(PlayerSeasonStats.is_current_club)
        )
    }


def stability(session, positions: dict[int, str]) -> dict:
    prev_inputs, cur_inputs = season_inputs(session, positions)
    before, after = season_vectors(prev_inputs, 900), season_vectors(cur_inputs, 600)
    out = {}
    for pos in sorted(set(before) & set(after)):
        ids = sorted(after[pos])
        matrix = np.array([after[pos][i] for i in ids])
        ranks = []
        for pid in set(before[pos]) & set(after[pos]):
            d = np.sqrt(((matrix - np.array(before[pos][pid])) ** 2).sum(axis=1))
            ranks.append(int((d < d[ids.index(pid)]).sum()) + 1)
        if ranks:
            out[pos] = {
                "players": len(ranks),
                "pool": len(ids),
                "median_rank": median(ranks),
                "median_rank_share": round(median(ranks) / len(ids), 3),
            }
    return out


def main() -> None:
    with SessionLocal() as session:
        version = session.scalar(select(StyleVectorVersion).where(StyleVectorVersion.is_current))
        if version is None:
            raise SystemExit("no build yet: run app.similarity.build")
        vectors = session.scalars(
            select(PlayerStyleVector).where(PlayerStyleVector.version_id == version.id)
        ).all()
        groups: dict[str, list[PlayerStyleVector]] = defaultdict(list)
        for v in sorted(vectors, key=lambda v: v.player_id):
            groups[v.position.value].append(v)
        positions = current_positions(session)
        roles = tm_roles(session)
        print(f"build v{version.id}, window {version.window_seasons}")
        print(f"\nrole agreement (top {K}, Transfermarkt role; lift = observed / random):")
        for pos, r in role_agreement(groups, roles).items():
            verdict = "" if r["passes"] is None else ("  PASS" if r["passes"] else "  FAIL")
            print(
                f"  {pos}: n={r['n']}, random {r['expected']:.0%}; "
                f"full {r['full']['same_role']:.0%} (lift {r['full']['lift']}), "
                f"attacking-only {r['attacking_only']['same_role']:.0%} "
                f"(lift {r['attacking_only']['lift']}){verdict}"
            )
        print("\nstability (own vector's rank across seasons; lower is better):")
        for pos, r in stability(session, positions).items():
            print(
                f"  {pos}: {r['players']} players, median rank {r['median_rank']} of "
                f"{r['pool']} ({r['median_rank_share']:.0%})"
            )


if __name__ == "__main__":
    main()
