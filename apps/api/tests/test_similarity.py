"""Style vectors: normalisation (pure), the build job and the similar-players
endpoint. Synthetic players only; the window is 2025-26 (past totals) plus
2026-27 (current, per club)."""

from datetime import date
from decimal import Decimal
from math import sqrt

import pytest
from sqlalchemy import func, select

from app.models import (
    Club,
    Player,
    PlayerSeasonStats,
    PlayerSeasonTotals,
    PlayerStyleVector,
    Position,
    Season,
    StyleVectorVersion,
)
from app.similarity.build import build
from app.similarity.vectors import (
    CLIP,
    METRICS,
    WEIGHTS,
    PlayerInput,
    fingerprint,
    per90s,
    reference,
    zscores,
)

# ---------- Normalisation (pure) ----------


def rates(**kw):
    return {m: kw.get(m, 0.0) for m in METRICS}


def test_per90_comes_from_pooled_totals():
    p = PlayerInput(
        1, "DEF", minutes_window=1350, minutes_current=450,
        totals={"xg": Decimal("4.50"), "xa": Decimal("1.50"), "tackles": 30, "cbi": 120,
                "recoveries": 75},
    )  # fmt: skip
    assert per90s(p) == pytest.approx(
        {"xg": 0.3, "xa": 0.1, "tackles": 2.0, "cbi": 8.0, "recoveries": 5.0}
    )


def test_reference_is_the_mean_and_population_sd_of_the_group():
    ref = reference([rates(xg=1.0), rates(xg=2.0), rates(xg=3.0)])
    assert ref["xg"] == pytest.approx({"mean": 2.0, "sd": sqrt(2 / 3), "n": 3})
    assert ref["cbi"] == {"mean": 0.0, "sd": 0.0, "n": 3}


def test_zscores_by_hand():
    ref = reference([rates(xg=1.0, tackles=2.0), rates(xg=3.0, tackles=4.0)])  # sd 1 each
    z = zscores(rates(xg=3.0, tackles=2.0), ref, WEIGHTS["DEF"])
    assert z == pytest.approx([1.0, 0.0, -1.0, 0.0, 0.0])  # no spread in xa/cbi/recoveries: 0


def test_zscores_are_clipped():
    group = [rates(xg=0.0)] * 99 + [rates(xg=10.0)]
    ref = reference(group)
    assert zscores(rates(xg=10.0), ref, WEIGHTS["MID"])[0] == CLIP  # raw z is 9.95
    assert zscores(rates(xg=-100.0), ref, WEIGHTS["MID"])[0] == -CLIP


def test_forwards_cbi_carries_no_weight():
    ref = reference([rates(cbi=1.0), rates(cbi=3.0)])
    assert zscores(rates(cbi=3.0), ref, WEIGHTS["FWD"])[METRICS.index("cbi")] == 0.0
    assert zscores(rates(cbi=3.0), ref, WEIGHTS["DEF"])[METRICS.index("cbi")] == 1.0


def test_fingerprint_depends_on_inputs_not_their_order():
    a = PlayerInput(1, "DEF", 900, 0, dict.fromkeys(METRICS, 1))
    b = PlayerInput(2, "MID", 950, 10, dict.fromkeys(METRICS, 2))
    window = ["2025-26", "2026-27"]
    assert fingerprint([a, b], window) == fingerprint([b, a], window)
    assert fingerprint([a, b], window) != fingerprint(
        [a, PlayerInput(2, "MID", 951, 11, b.totals)], window
    )
    assert fingerprint([a], window) != fingerprint([a], ["2024-25", "2025-26"])


# ---------- Build ----------

TODAY = date.today()


def born(age: int) -> date:
    return date(TODAY.year - age - 1, 1, 1) if TODAY.month == 1 else date(TODAY.year - age, 1, 1)


@pytest.fixture
def league(session_factory):
    """Current players; each is (position, birth date, current rows, prev totals).
    A row is (club, minutes, xg, xa, tackles, cbi, recoveries)."""
    players = {
        # Centre-backs: lots of CBI, few chances.
        "Stopper": ("DEF", born(30), [("ars", 900, 0.3, 0.2, 15, 90, 50)],
                    (1800, 0.6, 0.4, 30, 180, 100)),
        "Wall": ("DEF", born(25), [("ars", 900, 0.3, 0.3, 14, 85, 48)],
                 (1800, 0.5, 0.5, 29, 170, 98)),
        # Full-backs: creative, fewer clearances.
        "Overlap": ("DEF", born(23), [("cov", 900, 0.8, 2.5, 25, 30, 70)],
                    (1800, 1.6, 5.0, 50, 60, 140)),
        "Wingback": ("DEF", None, [("cov", 900, 0.9, 2.2, 24, 35, 72)],
                     (1800, 1.8, 4.6, 48, 70, 142)),
        # Mid-season transfer: two current rows, no past season.
        "Mover": ("DEF", born(27), [("cov", 450, 0.1, 0.1, 6, 40, 20),
                                    ("ars", 450, 0.2, 0.1, 8, 45, 22)], None),
        "Rookie": ("DEF", born(19), [("ars", 899, 0.2, 0.2, 10, 60, 40)], None),  # 899 minutes
        "Gap": ("DEF", born(28), [("ars", 900, 0.2, 0.2, None, 60, 40)], None),  # null tackles
        "Holder": ("MID", born(26), [("ars", 900, 0.4, 0.6, 30, 40, 90)], None),
        "Creator": ("MID", born(24), [("cov", 900, 1.5, 3.0, 8, 5, 40)], None),
        "Striker": ("FWD", born(27), [("ars", 900, 6.0, 1.0, 5, 10, 20)], None),
        "Presser": ("FWD", born(22), [("cov", 900, 3.0, 2.0, 15, 3, 45)], None),
        "Keeper": ("GK", born(31), [("cov", 900, 0.0, 0.1, 0, 20, 30)], None),
    }  # fmt: skip
    with session_factory() as session, session.begin():
        prev = Season(label="2025-26")
        cur = Season(label="2026-27", is_current=True)
        clubs = {
            "ars": Club(slug="arsenal", name="Arsenal", short_name="ARS"),
            "cov": Club(slug="coventry-city", name="Coventry City", short_name="COV"),
        }
        session.add_all([prev, cur, *clubs.values()])
        session.flush()
        ids = {}
        for name, (pos, birth, rows, past) in players.items():
            p = Player(name=name, display_name=name, birth_date=birth)
            session.add(p)
            session.flush()
            ids[name] = p.id
            for i, (club, mins, xg, xa, tk, cbi, rec) in enumerate(rows):
                session.add(
                    PlayerSeasonStats(
                        player_id=p.id, season_id=cur.id, club_id=clubs[club].id,
                        position=Position(pos), is_current_club=i == len(rows) - 1,
                        appearances=10, minutes=mins, goals=0, assists=0, xg=Decimal(str(xg)),
                        xa=Decimal(str(xa)), xg_conceded=Decimal("1"), saves=0, tackles=tk,
                        cbi=cbi, recoveries=rec, source="fpl",
                    )
                )  # fmt: skip
            if past:
                mins, xg, xa, tk, cbi, rec = past
                session.add(
                    PlayerSeasonTotals(
                        player_id=p.id, season_id=prev.id, source="fpl", minutes=mins, starts=20,
                        goals=0, assists=0, xg=Decimal(str(xg)), xa=Decimal(str(xa)),
                        xg_conceded=Decimal("1"), saves=0, tackles=tk, cbi=cbi, recoveries=rec,
                        goals_conceded=0, clean_sheets=0, penalties_saved=0,
                    )
                )  # fmt: skip
    return ids


def run_build(session_factory):
    with session_factory() as session, session.begin():
        return build(session)


def vectors(session_factory, version_id=None):
    with session_factory() as session:
        stmt = select(PlayerStyleVector)
        if version_id:
            stmt = stmt.where(PlayerStyleVector.version_id == version_id)
        return {v.player_id: v for v in session.scalars(stmt)}


def test_build_gives_vectors_only_to_eligible_outfield_players(session_factory, league):
    summary = run_build(session_factory)
    assert summary["vectors"] == {"DEF": 5, "MID": 2, "FWD": 2}
    assert summary["skipped"] == {
        "goalkeeper": 1,
        "under_900_minutes": 1,  # Rookie
        "defensive_counts_missing": 1,  # Gap: null is never treated as 0
    }
    got = vectors(session_factory)
    for name in ("Keeper", "Rookie", "Gap"):
        assert league[name] not in got


def test_window_pools_both_seasons_and_both_clubs(session_factory, league):
    run_build(session_factory)
    got = vectors(session_factory)
    stopper = got[league["Stopper"]]
    assert (stopper.minutes_window, stopper.minutes_current) == (2700, 900)
    assert stopper.per90["cbi"] == pytest.approx(270 / 2700 * 90)
    mover = got[league["Mover"]]
    assert (mover.minutes_window, mover.minutes_current) == (900, 900)
    assert mover.per90["tackles"] == pytest.approx(14 / 900 * 90)


def test_stored_z_scores_match_the_group_reference(session_factory, league):
    run_build(session_factory)
    got = vectors(session_factory)
    with session_factory() as session:
        version = session.scalar(select(StyleVectorVersion))
    defenders = [v for v in got.values() if v.position == Position.DEF]
    for m in METRICS:
        values = [v.per90[m] for v in defenders]
        mean = sum(values) / len(values)
        sd = sqrt(sum((x - mean) ** 2 for x in values) / len(values))
        assert version.reference["DEF"][m]["mean"] == pytest.approx(mean)
        for v in defenders:
            assert v.z[m] == pytest.approx(max(-CLIP, min(CLIP, (v.per90[m] - mean) / sd)))
            assert list(v.embedding)[METRICS.index(m)] == pytest.approx(v.z[m])
    assert all(v.z["cbi"] == 0.0 for v in got.values() if v.position == Position.FWD)


def test_unchanged_rebuild_writes_nothing(session_factory, league):
    first = run_build(session_factory)
    again = run_build(session_factory)
    assert again == {"version_id": first["version_id"], "written": 0, "status": "unchanged"}
    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(StyleVectorVersion)) == 1


def test_changed_inputs_make_a_new_current_version_and_keep_the_old(session_factory, league):
    first = run_build(session_factory)
    with session_factory() as session, session.begin():
        row = session.scalar(
            select(PlayerSeasonStats).where(PlayerSeasonStats.player_id == league["Holder"])
        )
        row.minutes, row.appearances = 990, 11
    second = run_build(session_factory)
    assert second["status"] == "built" and second["version_id"] != first["version_id"]
    with session_factory() as session:
        current = session.scalars(
            select(StyleVectorVersion.id).where(StyleVectorVersion.is_current)
        ).all()
    assert current == [second["version_id"]]
    assert len(vectors(session_factory, first["version_id"])) == 9  # old build intact
    assert vectors(session_factory, second["version_id"])[league["Holder"]].minutes_window == 990


# ---------- Endpoint ----------


def similar(client, pid, **params):
    r = client.get(f"/players/{pid}/similar", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_no_build_yet(client, league):
    assert similar(client, league["Stopper"])["unavailable_reason"] == "no_build"


def test_nearest_are_same_position_ordered_by_euclidean_distance(client, session_factory, league):
    run_build(session_factory)
    out = similar(client, league["Stopper"])
    assert out["unavailable_reason"] is None and out["window_seasons"] == ["2025-26", "2026-27"]
    names = [p["name"] for p in out["players"]]
    assert names[0] == "Wall"  # the other centre-back
    assert set(names) == {"Wall", "Overlap", "Wingback", "Mover"}  # defenders only, not self
    # Matches a brute-force Euclidean distance over the stored vectors.
    got = vectors(session_factory)
    me = list(got[league["Stopper"]].embedding)
    for p in out["players"]:
        other = list(got[p["player_id"]].embedding)
        assert p["distance"] == pytest.approx(
            sqrt(sum((a - b) ** 2 for a, b in zip(me, other, strict=True)))
        )
    assert [p["distance"] for p in out["players"]] == sorted(p["distance"] for p in out["players"])
    assert out["players"][0]["club"]["slug"] == "arsenal"
    # Similarity: share of the 4 other defenders further away (ties count half).
    assert out["pool_size"] == 4
    assert [p["similarity"] for p in out["players"]] == [87.5, 62.5, 37.5, 12.5]


def test_filters_by_age_and_minutes(client, session_factory, league):
    run_build(session_factory)
    full = {p["name"]: p["similarity"] for p in similar(client, league["Stopper"])["players"]}
    young = similar(client, league["Stopper"], max_age=26)
    # Filters never change a score: it's ranked against the whole group.
    assert all(p["similarity"] == full[p["name"]] for p in young["players"])
    assert {p["name"] for p in young["players"]} == {"Wall", "Overlap"}  # 25 and 23
    assert young["unknown_age_excluded"] == 1  # Wingback has no birth date
    old = similar(client, league["Stopper"], min_age=26)
    assert {p["name"] for p in old["players"]} == {"Mover"}
    busy = similar(client, league["Stopper"], min_minutes=2000)
    assert {p["name"] for p in busy["players"]} == {"Wall", "Overlap", "Wingback"}
    # The floor never drops below the build's minimum.
    assert similar(client, league["Stopper"], min_minutes=0)["players"]
    assert similar(client, league["Stopper"], limit=1)["players"][0]["name"] == "Wall"


@pytest.mark.parametrize(
    ("name", "reason"), [("Keeper", "goalkeeper"), ("Rookie", "under_min_minutes")]
)
def test_says_why_there_is_no_answer(client, session_factory, league, name, reason):
    run_build(session_factory)
    out = similar(client, league[name])
    assert out["unavailable_reason"] == reason and out["players"] == []


def test_bad_requests(client, session_factory, league):
    run_build(session_factory)
    assert client.get("/players/999999/similar").status_code == 404
    assert client.get(f"/players/{league['Stopper']}/similar?limit=26").status_code == 422
    assert (
        client.get(f"/players/{league['Stopper']}/similar?min_age=30&max_age=20").status_code == 422
    )
