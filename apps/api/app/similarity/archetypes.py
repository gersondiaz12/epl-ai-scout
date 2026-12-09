"""Playstyle archetypes: clusters of style vectors within one FPL group.
Pure functions; app.similarity.archetypes_cli does the I/O.

Fit rarely, assign every time (the valuation pattern):
- A fit is an explicit, operator-run step over one style build: Ward
  agglomerative clustering (deterministic, no random start) of the stored
  embeddings, input sorted by player id, cut at a fixed K per group. Each
  cluster's centroid is the mean of its members' z-scores and per-90s.
- Assignment is the nearest stored centroid to a player's current vector
  (Euclidean, ties to the lower ordinal), done at read time. Between fits the
  centroids are frozen, so a player changes archetype only when their own
  vector moves.
- A refit matches its clusters to the previous active fit's (Hungarian
  matching on centroid distance); a match within MATCH_MAX keeps the
  lineage, and with it any operator name.

K is fixed here per group and never chosen during a fit. It was chosen once
from `npm run api:archetypes:explore` (2026-12-09, see K below): the smallest K whose
silhouette is within K_SILHOUETTE_TOLERANCE of the group's best, with every
cluster at least MIN_SIZE players. A group is used only if its fit passes the
bars below; Transfermarkt role lift is reported, never a bar.
"""

import hashlib
import json
from dataclasses import dataclass, field

import numpy as np
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.optimize import linear_sum_assignment

from app.similarity.vectors import METRICS, WEIGHTS

FITTER_VERSION = "1"
ALGORITHM = "ward"
GROUPS = ("DEF", "MID", "FWD")  # goalkeepers have no style vectors
# From explore on style build 1 (DEF 115, MID 140, FWD 34 players): DEF and
# MID pick K=2 (K=3 for DEF loses stability: ARI 0.18). No FWD K has every
# cluster at MIN_SIZE (34 players), so FWD fails its bars and gets none.
K: dict[str, int] = {"DEF": 2, "MID": 2, "FWD": 2}
K_RANGE = range(2, 7)  # what explore reports
K_SILHOUETTE_TOLERANCE = 0.02
MIN_SIZE = 10  # players per cluster
SILHOUETTE_MIN = 0.20
SHUFFLED_MARGIN = 0.05  # real silhouette - shuffled-feature silhouette
ARI_MIN = 0.30  # cross-season stability
MATCH_MAX = 1.0  # centroid distance (z units) that keeps a lineage across fits
SEED = 0  # the shuffled-feature control only; the fit itself has no randomness
NAME_SECOND_MIN = 0.5  # |z| a second metric needs to appear in a name
NAME_BALANCED_MAX = 0.5  # every |z| below this: "Balanced"

# One phrase per metric and sign of the centroid's z-score.
PHRASES: dict[str, tuple[str, str]] = {
    "xg": ("Goal threat", "Low shot volume"),
    "xa": ("Chance creator", "Low creation"),
    "tackles": ("Ball-winner", "Few tackles"),
    "cbi": ("Box defender", "Few clearances"),
    "recoveries": ("Recoverer", "Few recoveries"),
}


@dataclass
class Cluster:
    ordinal: int  # 1-based, by centroid xG z descending, then the centroid
    members: list[int]  # player ids, sorted
    centroid_z: dict[str, float]
    centroid_per90: dict[str, float]
    distinctive: list[dict] = field(default_factory=list)
    name: str = ""


def _round(x: float) -> float:
    return round(float(x), 6)


def ward(matrix: np.ndarray, k: int) -> list[int]:
    """Cluster labels 0..k-1 in order of first appearance (row order)."""
    raw = fcluster(linkage(matrix, method="ward"), t=k, criterion="maxclust")
    order: dict[int, int] = {}
    return [order.setdefault(int(r), len(order)) for r in raw]


def fit_group(
    rows: list[tuple[int, list[float], dict[str, float]]], k: int
) -> tuple[list[Cluster], dict[int, int]]:
    """Ward clusters of (player_id, embedding, per90) rows. Returns the
    clusters in canonical order and each player's ordinal."""
    rows = sorted(rows, key=lambda r: r[0])
    matrix = np.array([r[1] for r in rows], dtype=float)
    labels = ward(matrix, k)
    clusters = []
    for lab in sorted(set(labels)):
        idx = [i for i, x in enumerate(labels) if x == lab]
        z = matrix[idx].mean(axis=0)
        clusters.append(
            Cluster(
                ordinal=0,
                members=[rows[i][0] for i in idx],
                centroid_z={m: _round(v) for m, v in zip(METRICS, z, strict=True)},
                centroid_per90={m: _round(np.mean([rows[i][2][m] for i in idx])) for m in METRICS},
            )
        )
    clusters.sort(key=lambda c: (-c.centroid_z["xg"], [c.centroid_z[m] for m in METRICS]))
    for i, c in enumerate(clusters, 1):
        c.ordinal = i
    ordinal = {pid: c.ordinal for c in clusters for pid in c.members}
    return clusters, ordinal


def nearest(embedding: list[float], centroids: list[list[float]]) -> tuple[int, float]:
    """Index of the nearest centroid and its distance; ties go to the lower
    index (centroids are passed in ordinal order)."""
    d = np.sqrt(((np.array(centroids) - np.array(embedding)) ** 2).sum(axis=1))
    i = int(np.argmin(d))  # argmin returns the first minimum
    return i, float(d[i])


def silhouette(matrix: np.ndarray, labels: list[int]) -> float:
    """Mean silhouette (Euclidean). A point alone in its cluster scores 0."""
    labels_a = np.array(labels)
    if len(set(labels)) < 2:
        return 0.0
    d = np.sqrt(((matrix[:, None, :] - matrix[None, :, :]) ** 2).sum(axis=2))
    scores = []
    for i in range(len(matrix)):
        own = labels_a == labels_a[i]
        if own.sum() == 1:
            scores.append(0.0)
            continue
        a = d[i, own].sum() / (own.sum() - 1)
        b = min(d[i, labels_a == other].mean() for other in set(labels) if other != labels_a[i])
        scores.append((b - a) / max(a, b) if max(a, b) > 0 else 0.0)
    return float(np.mean(scores))


def ari(a: list[int], b: list[int]) -> float:
    """Adjusted Rand index of two labellings of the same items."""
    n = len(a)
    if n < 2:
        return 0.0
    pairs: dict[tuple[int, int], int] = {}
    for x, y in zip(a, b, strict=True):
        pairs[(x, y)] = pairs.get((x, y), 0) + 1

    def c2(x: int) -> float:
        return x * (x - 1) / 2

    rows: dict[int, int] = {}
    cols: dict[int, int] = {}
    for (x, y), v in pairs.items():
        rows[x] = rows.get(x, 0) + v
        cols[y] = cols.get(y, 0) + v
    index = sum(c2(v) for v in pairs.values())
    sum_rows, sum_cols = sum(c2(v) for v in rows.values()), sum(c2(v) for v in cols.values())
    expected = sum_rows * sum_cols / c2(n)
    top = (sum_rows + sum_cols) / 2
    return 1.0 if top == expected else float((index - expected) / (top - expected))


def shuffled(matrix: np.ndarray, seed: int = SEED) -> np.ndarray:
    """Each column permuted independently: the same marginals, no structure."""
    rng = np.random.default_rng(seed)
    out = matrix.copy()
    for j in range(out.shape[1]):
        out[:, j] = rng.permutation(out[:, j])
    return out


def distinctive(centroid_z: dict[str, float], per90: dict[str, float], group: str) -> list[dict]:
    """The centroid's metrics by |z| descending (ties in METRICS order),
    leaving out metrics the group weights at 0."""
    used = [m for m, w in zip(METRICS, WEIGHTS[group], strict=True) if w != 0]
    ranked = sorted(used, key=lambda m: (-abs(centroid_z[m]), METRICS.index(m)))
    return [{"metric": m, "z": centroid_z[m], "per90": per90[m]} for m in ranked]


def _phrase(d: dict) -> str:
    high, low = PHRASES[d["metric"]]
    return high if d["z"] >= 0 else low


def name_clusters(clusters: list[Cluster], group: str) -> None:
    """Deterministic names from each centroid's most distinctive metrics:
    the top metric's phrase, plus " / " and the second's when |z| >= 0.5;
    "Balanced" when every |z| < 0.5. A duplicate within the group adds the
    next distinctive phrase, then a number."""
    for c in clusters:
        c.distinctive = distinctive(c.centroid_z, c.centroid_per90, group)
    depth = {c.ordinal: 0 for c in clusters}

    def base(c: Cluster) -> list[str]:
        d = c.distinctive
        if all(abs(x["z"]) < NAME_BALANCED_MAX for x in d):
            parts = ["Balanced"]
        else:
            parts = [_phrase(d[0])]
            if len(d) > 1 and abs(d[1]["z"]) >= NAME_SECOND_MIN:
                parts.append(_phrase(d[1]))
        extra = [_phrase(x) for x in d if _phrase(x) not in parts]
        return parts + extra[: depth[c.ordinal]]

    for _ in range(len(METRICS)):
        names = {c.ordinal: " / ".join(base(c)) for c in clusters}
        dupes = [c for c in clusters if list(names.values()).count(names[c.ordinal]) > 1]
        if not dupes:
            break
        for c in dupes:
            depth[c.ordinal] += 1
    names = {c.ordinal: " / ".join(base(c)) for c in clusters}
    seen: dict[str, int] = {}
    for c in clusters:  # ordinal order
        n = names[c.ordinal]
        seen[n] = seen.get(n, 0) + 1
        c.name = n if seen[n] == 1 else f"{n} ({seen[n]})"


def match_lineages(
    new: list[list[float]], old: list[tuple[int, list[float]]], max_distance: float = MATCH_MAX
) -> list[int | None]:
    """For each new centroid, the lineage of the old centroid it matches
    (minimum total distance, one to one), or None beyond max_distance."""
    out: list[int | None] = [None] * len(new)
    if not new or not old:
        return out
    cost = np.sqrt(
        ((np.array(new)[:, None, :] - np.array([o[1] for o in old])[None, :, :]) ** 2).sum(axis=2)
    )
    for i, j in zip(*linear_sum_assignment(cost), strict=True):
        if cost[i, j] <= max_distance:
            out[int(i)] = old[int(j)][0]
    return out


def settings() -> dict:
    return {
        "fitter": FITTER_VERSION,
        "algorithm": ALGORITHM,
        "k": K,
        "min_size": MIN_SIZE,
        "silhouette_min": SILHOUETTE_MIN,
        "shuffled_margin": SHUFFLED_MARGIN,
        "ari_min": ARI_MIN,
        "match_max": MATCH_MAX,
        "seed": SEED,
        "phrases": PHRASES,
        "name_second_min": NAME_SECOND_MIN,
        "name_balanced_max": NAME_BALANCED_MAX,
    }


def fingerprint(vector_fingerprint: str, previous_fit_id: int | None) -> str:
    """The same style build, settings and predecessor give the same fit."""
    payload = {"vectors": vector_fingerprint, "previous": previous_fit_id, **settings()}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def passes(m: dict) -> bool:
    return (
        m["silhouette"] >= SILHOUETTE_MIN
        and m["silhouette"] - m["shuffled_silhouette"] >= SHUFFLED_MARGIN
        and m["ari"] is not None
        and m["ari"] >= ARI_MIN
        and m["min_size"] >= MIN_SIZE
    )
