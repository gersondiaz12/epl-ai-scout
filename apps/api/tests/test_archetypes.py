"""Playstyle archetypes (app/similarity/archetypes.py): clustering, the
checks, naming and lineages, on values worked out by hand. Pure; no database."""

import random

import numpy as np
import pytest

from app.similarity import archetypes as a
from app.similarity.vectors import METRICS

ZERO90 = dict.fromkeys(METRICS, 0.0)


def blobs():
    """Two obvious groups: ids 1-3 near the origin, ids 4-6 high on xG."""
    near = [(1, [0.0, 0, 0, 0, 0]), (2, [0.1, 0, 0, 0, 0]), (3, [0.0, 0.1, 0, 0, 0])]
    far = [(4, [2.0, 0, 0, 0, 0]), (5, [2.1, 0, 0, 0, 0]), (6, [2.0, 0.1, 0, 0, 0])]
    return [(pid, v, {**ZERO90, "xg": v[0]}) for pid, v in near + far]


def test_ward_finds_the_two_groups_and_orders_them_by_xg():
    clusters, ordinal = a.fit_group(blobs(), 2)
    # The high-xG group is ordinal 1; centroids are member means.
    assert [c.members for c in clusters] == [[4, 5, 6], [1, 2, 3]]
    assert ordinal == {4: 1, 5: 1, 6: 1, 1: 2, 2: 2, 3: 2}
    assert clusters[0].centroid_z["xg"] == round((2.0 + 2.1 + 2.0) / 3, 6)
    assert clusters[1].centroid_z["xa"] == round(0.1 / 3, 6)
    assert clusters[0].centroid_per90["xg"] == clusters[0].centroid_z["xg"]


def test_fit_is_the_same_in_any_input_order():
    rows = blobs()
    first = a.fit_group(rows, 2)
    random.Random(7).shuffle(rows)
    assert a.fit_group(rows, 2) == first


def test_silhouette_by_hand():
    # Points 0, 1, 10, 11 in two pairs. Point 0: a = 1, b = (10 + 11)/2 = 10.5,
    # s = 9.5/10.5; point 1: a = 1, b = 9.5, s = 8.5/9.5; the others mirror.
    m = np.array([[0.0], [1.0], [10.0], [11.0]])
    expected = (9.5 / 10.5 + 8.5 / 9.5) / 2
    assert a.silhouette(m, [0, 0, 1, 1]) == pytest.approx(expected)
    assert a.silhouette(m, [0, 0, 0, 0]) == 0.0


def test_adjusted_rand_index_by_hand():
    assert a.ari([0, 0, 1, 1], [5, 5, 9, 9]) == 1.0  # same partition, other labels
    # Every pair split differently: index 0, expected 2*2/6, max 2 -> -0.5.
    assert a.ari([0, 0, 1, 1], [0, 1, 0, 1]) == pytest.approx(-0.5)


def test_nearest_centroid_ties_go_to_the_lower_ordinal():
    assert a.nearest([1.0, 0, 0, 0, 0], [[0.0] * 5, [2.0, 0, 0, 0, 0]]) == (0, 1.0)
    assert a.nearest([1.9, 0, 0, 0, 0], [[0.0] * 5, [2.0, 0, 0, 0, 0]])[0] == 1


def test_shuffled_control_keeps_each_column_and_is_seeded():
    m = np.arange(20, dtype=float).reshape(4, 5)
    s = a.shuffled(m)
    assert sorted(s[:, 0]) == sorted(m[:, 0]) and (a.shuffled(m) == s).all()


def cluster(ordinal, **z):
    centroid = {**dict.fromkeys(METRICS, 0.0), **z}
    return a.Cluster(ordinal, [], centroid, dict.fromkeys(METRICS, 1.0))


def test_names_come_from_the_most_distinctive_metrics():
    cs = [
        cluster(1, xg=1.2, xa=0.6, tackles=-0.2),
        cluster(2, cbi=0.9, xa=-0.4),  # second |z| < 0.5: one phrase
        cluster(3, xg=0.3, tackles=-0.4),  # every |z| < 0.5
    ]
    a.name_clusters(cs, "MID")
    assert [c.name for c in cs] == ["Goal threat / Chance creator", "Box defender", "Balanced"]
    assert cs[0].distinctive[0] == {"metric": "xg", "z": 1.2, "per90": 1.0}
    assert [d["metric"] for d in cs[0].distinctive] == ["xg", "xa", "tackles", "cbi", "recoveries"]


def test_forwards_names_skip_the_zero_weight_metric():
    [c] = [cluster(1, cbi=2.0, recoveries=-0.8)]
    a.name_clusters([c], "FWD")
    assert c.name == "Few recoveries" and "cbi" not in [d["metric"] for d in c.distinctive]


def test_duplicate_names_add_the_next_phrase_then_a_number():
    cs = [cluster(1, xg=1.0, xa=0.6, tackles=0.2), cluster(2, xg=0.9, xa=0.7, tackles=-0.3)]
    a.name_clusters(cs, "MID")
    assert [c.name for c in cs] == [
        "Goal threat / Chance creator / Ball-winner",
        "Goal threat / Chance creator / Few tackles",
    ]
    same = [cluster(1, xg=1.0), cluster(2, xg=1.0)]
    a.name_clusters(same, "MID")
    assert same[1].name.endswith("(2)") and same[0].name != same[1].name


def test_lineages_survive_a_refit_and_a_moved_centroid_starts_a_new_one():
    old = [(7, [1.0, 0, 0, 0, 0]), (8, [-1.0, 0, 0, 0, 0])]
    # The same centroids in another order keep their lineages.
    assert a.match_lineages([[-1.0, 0, 0, 0, 0], [1.1, 0, 0, 0, 0]], old) == [8, 7]
    # One moves 2.5 away (beyond MATCH_MAX): a new lineage.
    assert a.match_lineages([[1.0, 0, 0, 0, 0], [-1.0, 2.5, 0, 0, 0]], old) == [7, None]
    assert a.match_lineages([[0.0] * 5], []) == [None]


def test_the_bars():
    ok = {"silhouette": 0.26, "shuffled_silhouette": 0.13, "ari": 0.39, "min_size": 57}
    assert a.passes(ok)
    assert not a.passes({**ok, "silhouette": 0.19})
    assert not a.passes({**ok, "shuffled_silhouette": 0.22})  # margin under 0.05
    assert not a.passes({**ok, "ari": 0.29})
    assert not a.passes({**ok, "ari": None})
    assert not a.passes({**ok, "min_size": 9})


def test_fingerprint_changes_with_the_build_settings_or_predecessor(monkeypatch):
    base = a.fingerprint("v1", None)
    assert a.fingerprint("v1", None) == base
    assert len({base, a.fingerprint("v2", None), a.fingerprint("v1", 3)}) == 3
    monkeypatch.setitem(a.K, "DEF", 3)
    assert a.fingerprint("v1", None) != base
