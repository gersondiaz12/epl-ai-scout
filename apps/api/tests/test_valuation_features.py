"""The valuation feature table: one row per player per season, nothing from
after the snapshot date.

Our players come from tests/fpl_payload.py: Striker (FWD, 2000-01-15),
Mover (DEF), Keeper (GK, no birth date), Forward (FWD). Feature season
2024-25: snapshot D = 2025-06-30, previous snapshot 2024-06-30.
"""

from datetime import UTC, date, datetime
from decimal import Decimal
from math import log

import pytest
from sqlalchemy import delete, select

from app.ingest.fpl import load
from app.models import (
    Player,
    PlayerContract,
    PlayerContractSnapshot,
    PlayerMarketValue,
    PlayerSeasonTotals,
    Season,
    SourceSnapshot,
)
from app.valuation.features import (
    FEATURES,
    STATIC,
    build,
    contract_years_left,
    previous_label,
    snapshot_date,
)
from tests import fpl_payload as fpl

D = date(2025, 6, 30)


def totals(player_id, season_id, minutes, **kw):
    base = dict(
        starts=minutes // 90,
        goals=0,
        assists=0,
        xg=Decimal("0"),
        xa=Decimal("0"),
        xg_conceded=Decimal("0"),
        saves=0,
        goals_conceded=0,
        clean_sheets=0,
        penalties_saved=0,
    )
    return PlayerSeasonTotals(
        player_id=player_id, season_id=season_id, source="fpl", minutes=minutes, **{**base, **kw}
    )


@pytest.fixture
def db(session_factory):
    with session_factory() as session, session.begin():
        load(session, fpl.bootstrap(), fpl.FIXTURES, fpl.HISTORIES)
    with session_factory() as session, session.begin():
        ids = {p.display_name: p.id for p in session.scalars(select(Player))}
        seasons = {}
        for label in ("2023-24", "2024-25", "2025-26"):
            s = Season(label=label)
            session.add(s)
            session.flush()
            seasons[label] = s.id
        snap = SourceSnapshot(
            source="transfermarkt", dataset="test", version="v1", files={},
            retrieved_at=datetime(2026, 1, 1, tzinfo=UTC),
        )  # fmt: skip
        session.add(snap)
        session.flush()

        def value(name, day, eur):
            session.add(
                PlayerMarketValue(
                    player_id=ids[name], source="transfermarkt", valued_on=day,
                    value_eur=eur, snapshot_id=snap.id,
                )
            )  # fmt: skip

        session.add_all(
            [
                totals(ids["Striker"], seasons["2023-24"], 900),
                totals(
                    ids["Striker"], seasons["2024-25"], 1800, goals=9, assists=3,
                    xg=Decimal("8.10"), xa=Decimal("2.70"), xg_conceded=Decimal("20.00"),
                    goals_conceded=18, clean_sheets=6,
                ),
                totals(ids["Mover"], seasons["2024-25"], 200),  # under 270 minutes
                totals(ids["Forward"], seasons["2024-25"], 1000),  # no post-season value
                totals(ids["Keeper"], seasons["2024-25"], 3420, saves=95, clean_sheets=12),
            ]
        )  # fmt: skip
        value("Striker", date(2024, 5, 30), 30_000_000)  # previous value
        value("Striker", date(2025, 6, 5), 40_000_000)  # target
        value("Keeper", date(2024, 6, 1), 5_000_000)
        value("Keeper", date(2025, 6, 10), 6_000_000)
        value("Forward", date(2025, 3, 1), 9_000_000)  # before the target window
        # Striker's contract as captured before D; Keeper's only in the current
        # contract table, which the features never read.
        session.add(
            PlayerContractSnapshot(
                player_id=ids["Striker"],
                source="transfermarkt",
                captured_on=date(2025, 3, 1),
                expires_on=date(2028, 6, 30),
                joined_on=date(2024, 7, 4),
                signed_on=date(2024, 7, 4),
                snapshot_id=snap.id,
            )
        )
        session.add(
            PlayerContract(
                player_id=ids["Keeper"], source="transfermarkt", expires_on=date(2027, 6, 30),
                joined_on=date(2020, 7, 1), signed_on=date(2020, 7, 1), snapshot_id=snap.id,
            )
        )  # fmt: skip
    return {"ids": ids, "seasons": seasons, "snap": snap.id}


def table(session_factory, label="2024-25"):
    with session_factory() as session:
        return build(session, label)


def as_dict(t):
    return {
        r.player_id: (r.features, r.target_value_id, r.target_value_eur, r.prev_value_id)
        for r in t.rows
    }


# ---------- Shape ----------


def test_dates():
    assert snapshot_date("2024-25") == D
    assert previous_label("2024-25") == "2023-24"


def test_one_row_per_player_per_season_with_skips_counted(session_factory, db):
    t = table(session_factory)
    assert t.snapshot == D
    assert sorted(r.player_id for r in t.rows) == sorted(
        [db["ids"]["Striker"], db["ids"]["Keeper"]]
    )
    assert dict(t.skipped) == {"under_270_minutes": 1, "no_post_season_value": 1}


def test_feature_list_is_locked_and_has_no_identifiers(session_factory, db):
    for r in table(session_factory).rows:
        assert tuple(r.features) == FEATURES
    assert not {"player_id", "name", "club", "season", "snapshot"} & set(FEATURES)
    assert set(STATIC) == {"age", "pos_gk", "pos_def", "pos_mid", "pos_fwd"}


def test_values(session_factory, db):
    rows = {r.player_id: r for r in table(session_factory).rows}
    s = rows[db["ids"]["Striker"]]
    f = s.features
    assert f["age"] == pytest.approx((D - date(2000, 1, 15)).days / 365.25)
    assert (f["pos_fwd"], f["pos_gk"], f["pos_def"], f["pos_mid"]) == (1.0, 0.0, 0.0, 0.0)
    assert f["minutes"] == 1800 and f["minutes_share"] == pytest.approx(1800 / 3420)
    assert f["xg_p90"] == pytest.approx(8.1 / 1800 * 90)
    assert f["goals_p90"] == pytest.approx(0.45)
    assert f["minutes_prev"] == 900
    assert f["log_prev_value"] == pytest.approx(log(30_000_000))
    assert s.target_value_eur == 40_000_000
    # Signed 2024-07-04, before D: three years left at 2025-06-30.
    assert f["contract_years_left"] == pytest.approx(3.0, abs=0.01)
    assert f["contract_known"] == 1.0
    k = rows[db["ids"]["Keeper"]].features
    # No 2023-24 row while 2023-24 is loaded: 0 league minutes, a real zero.
    assert k["age"] is None and k["pos_gk"] == 1.0 and k["minutes_prev"] == 0.0
    assert k["saves_p90"] == pytest.approx(95 / 3420 * 90)
    # Keeper's current contract was signed long before D, but no capture
    # exists from before D, so it isn't known at D.
    assert k["contract_years_left"] is None and k["contract_known"] == 0.0


def test_previous_minutes_are_unknown_only_when_that_season_isnt_loaded(session_factory, db):
    # 2023-24's previous season (2022-23) isn't in the fixture at all.
    (row,) = table(session_factory, "2023-24").rows  # Striker: target 2024-05-30
    assert row.features["minutes_prev"] is None


def test_feature_seasons_start_in_2022_23():
    from app.valuation.features import FIRST_FEATURE_SEASON

    assert FIRST_FEATURE_SEASON == "2022-23"


def test_contract_is_known_only_when_signed_by_the_snapshot():
    assert contract_years_left(date(2028, 6, 30), date(2024, 7, 1), D) == pytest.approx(3.0, 0.01)
    assert contract_years_left(date(2028, 6, 30), date(2025, 7, 1), D) is None  # signed after D
    assert contract_years_left(date(2028, 6, 30), None, D) is None
    assert contract_years_left(date(2025, 1, 1), date(2023, 1, 1), D) == 0.0  # expired


# ---------- Leakage: nothing after the snapshot date ----------


def test_data_after_the_snapshot_never_changes_a_feature(session_factory, db):
    """Fails if any feature (or the target) uses information dated after D,
    or a previous value dated after the previous snapshot."""
    before = as_dict(table(session_factory))
    ids, seasons = db["ids"], db["seasons"]
    with session_factory() as session, session.begin():

        def value(name, day, eur):
            session.add(
                PlayerMarketValue(
                    player_id=ids[name], source="transfermarkt", valued_on=day,
                    value_eur=eur, snapshot_id=db["snap"],
                )
            )  # fmt: skip

        value("Striker", date(2025, 7, 1), 999_000_000)  # the day after D
        value("Striker", date(2026, 10, 7), 1)  # much later
        value("Keeper", date(2025, 1, 15), 1)  # after the previous snapshot, before the window
        value("Forward", date(2025, 7, 15), 50_000_000)  # would give Forward a target
        session.add(totals(ids["Striker"], seasons["2025-26"], 3420, goals=40))  # a later season
        # Striker renews after D: a new capture, and the current contract changes.
        session.add(
            PlayerContractSnapshot(
                player_id=ids["Striker"],
                source="transfermarkt",
                captured_on=date(2025, 9, 2),
                expires_on=date(2031, 6, 30),
                joined_on=date(2024, 7, 4),
                renewed_on=date(2025, 9, 1),
                signed_on=date(2025, 9, 1),
                snapshot_id=db["snap"],
            )
        )
        session.add(
            PlayerContract(
                player_id=ids["Striker"],
                source="transfermarkt",
                expires_on=date(2031, 6, 30),
                renewed_on=date(2025, 9, 1),
                signed_on=date(2025, 9, 1),
                snapshot_id=db["snap"],
            )
        )
        # Keeper's current contract is replaced by a transfer after D.
        keeper = session.scalar(
            select(PlayerContract).where(PlayerContract.player_id == ids["Keeper"])
        )
        keeper.expires_on, keeper.joined_on, keeper.signed_on = (
            date(2029, 6, 30), date(2025, 8, 1), date(2025, 8, 1),
        )  # fmt: skip
    # Every feature, including whether it is missing, is unchanged.
    assert as_dict(table(session_factory)) == before


def test_deleting_everything_after_the_snapshot_gives_the_same_table(session_factory, db):
    """The general form: the table built from all data equals the table built
    from only the data that existed at D (static attributes aside)."""
    ids, seasons = db["ids"], db["seasons"]
    with session_factory() as session, session.begin():
        session.add(totals(ids["Striker"], seasons["2025-26"], 3000))
        session.add(
            PlayerMarketValue(
                player_id=ids["Keeper"], source="transfermarkt", valued_on=date(2026, 6, 1),
                value_eur=7_000_000, snapshot_id=db["snap"],
            )
        )  # fmt: skip
    full = as_dict(table(session_factory))
    with session_factory() as session, session.begin():
        session.execute(delete(PlayerMarketValue).where(PlayerMarketValue.valued_on > D))
        session.execute(
            delete(PlayerContractSnapshot).where(PlayerContractSnapshot.captured_on > D)
        )
        session.execute(delete(PlayerContract))  # the current contract never counts
        later = [sid for label, sid in seasons.items() if snapshot_date(label) > D]
        session.execute(delete(PlayerSeasonTotals).where(PlayerSeasonTotals.season_id.in_(later)))
    assert as_dict(table(session_factory)) == full
