"""Fit, check and activate playstyle archetypes. Operator-run; never part of
an ingest, never on a web request.

    uv run python -m app.similarity.archetypes_cli explore
    uv run python -m app.similarity.archetypes_cli fit
    uv run python -m app.similarity.archetypes_cli activate FIT_ID

- explore (read-only): per group and K in K_RANGE, the silhouette, the
  smallest cluster, cross-season stability (ARI) and the shuffled-feature
  silhouette, to choose archetypes.K.
- fit: fits the current style build with archetypes.K, checks every group
  against the bars, names the archetypes and matches them to the active
  fit's lineages. Stored, never activated. The same build, settings and
  predecessor find the existing fit and write nothing.
- activate: makes a passing fit the active one (the database refuses a
  failing one too).

Cross-season stability: Ward clusters of the previous season's own vectors
(>= 900 minutes, normalised within that season); each player's current-season
vector (>= 600 minutes, normalised within this season) is assigned to the
nearest of those centroids, exactly as the engine assigns. ARI between the two
labellings, for players in both.
"""

import argparse
import sys
from collections import defaultdict
from datetime import UTC, datetime

import numpy as np
from sqlalchemy import select, update

from app.db import SessionLocal
from app.models import (
    PlayerStyleVector,
    Position,
    StyleArchetype,
    StyleArchetypeFit,
    StyleVectorVersion,
)
from app.similarity import archetypes as a
from app.similarity.archetype_store import active_fit, archetypes
from app.similarity.evaluate import (
    current_positions,
    season_inputs,
    season_vectors,
    tm_roles,
)
from app.similarity.vectors import METRICS


def current_build(session):
    build = session.scalar(select(StyleVectorVersion).where(StyleVectorVersion.is_current))
    if build is None:
        raise SystemExit("no style build yet: run app.similarity.build")
    return build


def group_rows(session, build_id: int) -> dict[str, list[tuple[int, list[float], dict]]]:
    out: dict[str, list] = defaultdict(list)
    for v in session.scalars(
        select(PlayerStyleVector)
        .where(PlayerStyleVector.version_id == build_id)
        .order_by(PlayerStyleVector.player_id)
    ):
        out[v.position.value].append(
            (v.player_id, [float(x) for x in v.embedding], {m: float(v.per90[m]) for m in METRICS})
        )
    return out


def season_split(session) -> tuple[dict, dict]:
    """Previous-season and current-season vectors per group, each normalised
    within its own season (as app.similarity.evaluate's stability check)."""
    prev, cur = season_inputs(session, current_positions(session))
    return season_vectors(prev, 900), season_vectors(cur, 600)


def stability_ari(before: dict[int, list], after: dict[int, list], k: int) -> float | None:
    if len(before) <= k:
        return None
    clusters, ordinal = a.fit_group(
        [(pid, v, dict.fromkeys(METRICS, 0.0)) for pid, v in before.items()], k
    )
    centroids = [[c.centroid_z[m] for m in METRICS] for c in clusters]
    both = sorted(set(before) & set(after))
    if len(both) < 2:
        return None
    then = [ordinal[pid] for pid in both]
    now = [a.nearest(after[pid], centroids)[0] + 1 for pid in both]
    return round(a.ari(then, now), 3)


def role_lift(rows, ordinal: dict[int, int], roles: dict[int, str]) -> float | None:
    """Share of a player's cluster-mates with their Transfermarkt role,
    against the share among all players of the group. Reported only."""
    ids = [pid for pid, _, _ in rows if pid in roles]
    if len(ids) < 2:
        return None
    observed, expected = [], []
    for pid in ids:
        others = [q for q in ids if q != pid]
        mates = [q for q in others if ordinal[q] == ordinal[pid]]
        expected.append(sum(roles[q] == roles[pid] for q in others) / len(others))
        if mates:
            observed.append(sum(roles[q] == roles[pid] for q in mates) / len(mates))
    if not observed or not sum(expected):
        return None
    return round((sum(observed) / len(observed)) / (sum(expected) / len(expected)), 2)


def group_metrics(rows, k, before, after, roles) -> tuple[dict, list[a.Cluster], dict]:
    clusters, ordinal = a.fit_group(rows, k)
    matrix = np.array([r[1] for r in sorted(rows, key=lambda r: r[0])])
    labels = [ordinal[pid] for pid, _, _ in sorted(rows, key=lambda r: r[0])]
    shuffled_matrix = a.shuffled(matrix)
    m = {
        "n": len(rows),
        "k": k,
        "sizes": [len(c.members) for c in clusters],
        "min_size": min(len(c.members) for c in clusters),
        "silhouette": round(a.silhouette(matrix, labels), 3),
        "shuffled_silhouette": round(a.silhouette(shuffled_matrix, a.ward(shuffled_matrix, k)), 3),
        "ari": stability_ari(before, after, k),
        "role_lift": role_lift(rows, ordinal, roles),
    }
    m["passed"] = a.passes(m)
    return m, clusters, ordinal


def explore() -> None:
    with SessionLocal() as session:
        build = current_build(session)
        groups = group_rows(session, build.id)
        before, after = season_split(session)
        roles = tm_roles(session)
        print(f"style build v{build.id}: {', '.join(f'{g} {len(r)}' for g, r in groups.items())}")
        print("k  n    silhouette  shuffled  ARI    smallest  role lift  passes")
        for group in a.GROUPS:
            rows = groups.get(group, [])
            print(f"-- {group}")
            best = None
            results = []
            for k in a.K_RANGE:
                if len(rows) < k * a.MIN_SIZE:
                    print(f"{k}  too few players for {a.MIN_SIZE} per cluster")
                    continue
                m, _, _ = group_metrics(rows, k, before.get(group, {}), after.get(group, {}), roles)
                results.append(m)
                print(
                    f"{k}  {m['n']:<4} {m['silhouette']:<11} {m['shuffled_silhouette']:<9} "
                    f"{m['ari']!s:<6} {m['min_size']:<9} {m['role_lift']!s:<10} {m['passed']}"
                )
            sized = [m for m in results if m["min_size"] >= a.MIN_SIZE]
            if sized:
                top = max(m["silhouette"] for m in sized)
                best = min(
                    m["k"] for m in sized if m["silhouette"] >= top - a.K_SILHOUETTE_TOLERANCE
                )
            print(f"   rule picks K={best}; configured K={a.K.get(group)}")


def fit() -> None:
    with SessionLocal() as session, session.begin():
        build = current_build(session)
        previous = active_fit(session)
        fp = a.fingerprint(build.input_fingerprint, previous.id if previous else None)
        existing = session.scalar(
            select(StyleArchetypeFit).where(StyleArchetypeFit.fingerprint == fp)
        )
        if existing is not None:
            print(f"unchanged: fit {existing.id} already covers this build and these settings")
            report(session, existing)
            return
        groups = group_rows(session, build.id)
        before, after = season_split(session)
        roles = tm_roles(session)
        old = archetypes(session, previous.id) if previous else []
        last = select(StyleArchetype.lineage_id).order_by(StyleArchetype.lineage_id.desc())
        next_lineage = (session.scalar(last.limit(1)) or 0) + 1
        metrics, made = {}, []
        for group in a.GROUPS:
            rows = groups.get(group, [])
            k = a.K[group]
            if len(rows) <= k:
                metrics[group] = {"n": len(rows), "k": k, "passed": False, "note": "too few"}
                continue
            m, clusters, ordinal = group_metrics(
                rows, k, before.get(group, {}), after.get(group, {}), roles
            )
            a.name_clusters(clusters, group)
            prior = [
                (o.lineage_id, [o.centroid_z[x] for x in METRICS])
                for o in old
                if o.position.value == group and o.in_use
            ]
            centroids = [[c.centroid_z[x] for x in METRICS] for c in clusters]
            lineages = a.match_lineages(centroids, prior)
            if prior:  # churn: players keeping their lineage against the previous fit
                old_centroids = [p[1] for p in prior]
                kept = sum(
                    1
                    for pid, emb, _ in rows
                    if prior[a.nearest(emb, old_centroids)[0]][0] == lineages[ordinal[pid] - 1]
                )
                m["kept_lineage_share"] = round(kept / len(rows), 3)
            for c, lineage in zip(clusters, lineages, strict=True):
                if lineage is None:
                    lineage, next_lineage = next_lineage, next_lineage + 1
                made.append((group, c, lineage, m["passed"]))
            metrics[group] = m
        row = StyleArchetypeFit(
            fitted_at=datetime.now(UTC),
            vector_version_id=build.id,
            previous_fit_id=previous.id if previous else None,
            settings=a.settings(),
            metrics=metrics,
            passed=any(m["passed"] for m in metrics.values()),
            is_active=False,
            fingerprint=fp,
        )
        session.add(row)
        session.flush()
        session.add_all(
            StyleArchetype(
                fit_id=row.id,
                position=Position(group),
                ordinal=c.ordinal,
                lineage_id=lineage,
                centroid_z=c.centroid_z,
                centroid_per90=c.centroid_per90,
                size=len(c.members),
                default_name=c.name,
                distinctive=c.distinctive,
                in_use=passed,
            )
            for group, c, lineage, passed in made
        )
        session.flush()
        print(f"stored fit {row.id} (not active): passed={row.passed}")
        report(session, row)


def report(session, row: StyleArchetypeFit) -> None:
    for group, m in row.metrics.items():
        print(f"\n{group}: {m}")
        for arch in (x for x in archetypes(session, row.id) if x.position.value == group):
            top = ", ".join(
                f"{d['metric']} z {d['z']:+.2f} ({d['per90']:.2f}/90)" for d in arch.distinctive
            )
            print(
                f"  #{arch.ordinal} {arch.default_name} [lineage {arch.lineage_id}, "
                f"{arch.size} players, in use {arch.in_use}]: {top}"
            )


def activate(fit_id: int) -> None:
    with SessionLocal() as session, session.begin():
        row = session.get(StyleArchetypeFit, fit_id)
        if row is None:
            raise SystemExit(f"no fit {fit_id}")
        if not row.passed:
            raise SystemExit(f"fit {fit_id} failed its bars and can't be active")
        session.execute(
            update(StyleArchetypeFit).where(StyleArchetypeFit.is_active).values(is_active=False)
        )
        session.flush()
        row.is_active = True
        print(f"fit {fit_id} is active")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="archetypes")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("explore")
    sub.add_parser("fit")
    act = sub.add_parser("activate")
    act.add_argument("fit_id", type=int)
    args = parser.parse_args(argv)
    if args.command == "explore":
        explore()
    elif args.command == "fit":
        fit()
    else:
        activate(args.fit_id)


if __name__ == "__main__":
    main(sys.argv[1:])
