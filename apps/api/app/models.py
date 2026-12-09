"""Football tables owned by apps/api. apps/web keeps its own tables elsewhere.

Per-90 rates and percentiles are not stored: they are computed from the
totals and minutes below (see app/metrics.py), so a rate can never disagree
with the totals it came from.
"""

import enum
from datetime import date, datetime
from decimal import Decimal

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Double,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    Numeric,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# Stable constraint names so Alembic migrations are deterministic.
NAMING = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


class Position(enum.StrEnum):
    GK = "GK"
    DEF = "DEF"
    MID = "MID"
    FWD = "FWD"


class Season(Base):
    __tablename__ = "seasons"

    id: Mapped[int] = mapped_column(primary_key=True)
    label: Mapped[str] = mapped_column(String(7), unique=True)  # "2026-27"
    # Null for past seasons loaded from FPL's history, which gives only the
    # label ("2024/25"); dates are never guessed.
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    is_current: Mapped[bool] = mapped_column(default=False, server_default=text("false"))

    __table_args__ = (
        # At most one current season.
        Index(
            "uq_seasons_one_current",
            "is_current",
            unique=True,
            postgresql_where=text("is_current"),
        ),
    )


class Club(Base):
    __tablename__ = "clubs"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    short_name: Mapped[str] = mapped_column(String(3))
    ground: Mapped[str | None] = mapped_column(String(100))
    city: Mapped[str | None] = mapped_column(String(100))

    source_ids: Mapped[list["ClubSourceId"]] = relationship(
        back_populates="club", cascade="all, delete-orphan"
    )


class ClubSeason(Base):
    """Which clubs are in the league in a season."""

    __tablename__ = "club_seasons"

    club_id: Mapped[int] = mapped_column(
        ForeignKey("clubs.id", ondelete="CASCADE"), primary_key=True
    )
    season_id: Mapped[int] = mapped_column(
        ForeignKey("seasons.id", ondelete="CASCADE"), primary_key=True
    )
    promoted: Mapped[bool] = mapped_column(default=False, server_default=text("false"))

    club: Mapped[Club] = relationship()
    season: Mapped[Season] = relationship()


class Player(Base):
    __tablename__ = "players"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))  # known name, else first + second
    display_name: Mapped[str] = mapped_column(String(100))  # FPL web_name
    birth_date: Mapped[date | None] = mapped_column(Date)

    source_ids: Mapped[list["PlayerSourceId"]] = relationship(
        back_populates="player", cascade="all, delete-orphan"
    )
    season_stats: Mapped[list["PlayerSeasonStats"]] = relationship(
        back_populates="player", cascade="all, delete-orphan"
    )


class ClubSourceId(Base):
    """An external id for a club, e.g. ('fpl', '3') for Arsenal's stable FPL team code."""

    __tablename__ = "club_source_ids"

    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id", ondelete="CASCADE"))
    source: Mapped[str] = mapped_column(String(32))
    external_id: Mapped[str] = mapped_column(String(64))

    club: Mapped[Club] = relationship(back_populates="source_ids")

    __table_args__ = (
        UniqueConstraint("source", "external_id", name="uq_club_source_ids_source_external_id"),
        UniqueConstraint("club_id", "source", name="uq_club_source_ids_club_id_source"),
    )


# How a player_source_ids link was made (app.identity): checked in that order.
LINK_METHODS = (
    "exact_key",  # the source's own stable id (FPL code)
    "manual",  # an operator decision (player_match_decisions)
    "r1_same_words",  # same birth date, same name words in any order
    "r2_subset",  # same birth date, one name's words within the other's, given names agree
    "r3_alias",  # same birth date, equal after the reviewed alias table
    "r4_club",  # no birth date on one side: same name and same club this season
    "fuzzy",  # same birth date, word-aligned name score above the threshold
    "legacy",  # made before methods were recorded
)


class PlayerSourceId(Base):
    """An external id for a player, e.g. ('fpl', '223340'): FPL's stable element code.

    `method` says how the link was made; a `manual` link is never changed by a run.
    """

    __tablename__ = "player_source_ids"

    id: Mapped[int] = mapped_column(primary_key=True)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id", ondelete="CASCADE"))
    source: Mapped[str] = mapped_column(String(32))
    external_id: Mapped[str] = mapped_column(String(64))
    method: Mapped[str] = mapped_column(String(16), server_default=text("'legacy'"))
    score: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))  # fuzzy links only
    match_run_id: Mapped[int | None] = mapped_column(ForeignKey("match_runs.id"))
    matched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    player: Mapped[Player] = relationship(back_populates="source_ids")

    __table_args__ = (
        UniqueConstraint("source", "external_id", name="uq_player_source_ids_source_external_id"),
        UniqueConstraint("player_id", "source", name="uq_player_source_ids_player_id_source"),
        CheckConstraint(
            "method IN (" + ", ".join(f"'{m}'" for m in LINK_METHODS) + ")", name="method"
        ),
    )


# Nullable counts pass while null (SQL treats the check as unknown, not false).
DEFENSIVE_NON_NEGATIVE = (
    "starts >= 0 AND tackles >= 0 AND cbi >= 0 AND recoveries >= 0 "
    "AND goals_conceded >= 0 AND clean_sheets >= 0 AND penalties_saved >= 0"
)


class PlayerSeasonStats(Base):
    """League totals for one player at one club in one season.

    A mid-season transfer gives the player two rows in that season, one per club.
    """

    __tablename__ = "player_season_stats"

    id: Mapped[int] = mapped_column(primary_key=True)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id", ondelete="CASCADE"))
    season_id: Mapped[int] = mapped_column(ForeignKey("seasons.id", ondelete="CASCADE"))
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id", ondelete="CASCADE"))
    position: Mapped[Position] = mapped_column(
        Enum(Position, name="player_position", values_callable=lambda e: [m.value for m in e])
    )
    # True for the row at the club the source lists the player at today.
    is_current_club: Mapped[bool] = mapped_column(default=True, server_default=text("true"))

    appearances: Mapped[int] = mapped_column(Integer)
    minutes: Mapped[int] = mapped_column(Integer)
    goals: Mapped[int] = mapped_column(Integer)
    assists: Mapped[int] = mapped_column(Integer)
    xg: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    xa: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    xg_conceded: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    saves: Mapped[int] = mapped_column(Integer)
    # Defensive and goalkeeping counts. Nullable: rows loaded before these were
    # added stay null until the next ingest fills them.
    starts: Mapped[int | None] = mapped_column(Integer)
    tackles: Mapped[int | None] = mapped_column(Integer)
    cbi: Mapped[int | None] = mapped_column(Integer)  # clearances + blocks + interceptions
    recoveries: Mapped[int | None] = mapped_column(Integer)
    goals_conceded: Mapped[int | None] = mapped_column(Integer)  # while on the pitch
    clean_sheets: Mapped[int | None] = mapped_column(Integer)
    penalties_saved: Mapped[int | None] = mapped_column(Integer)
    # FPL's form: average FPL points per match over the last 30 days, as of
    # ingested_at. A snapshot, not a total, and it belongs to the player, so it
    # is set on the current-club row only (null on former-club rows). Can be
    # negative.
    form: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))

    source: Mapped[str] = mapped_column(String(32))
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    player: Mapped[Player] = relationship(back_populates="season_stats")
    club: Mapped[Club] = relationship()
    season: Mapped[Season] = relationship()

    __table_args__ = (
        UniqueConstraint(
            "player_id",
            "season_id",
            "club_id",
            name="uq_player_season_stats_player_season_club",
        ),
        Index("ix_player_season_stats_season_club", "season_id", "club_id"),
        CheckConstraint(
            "appearances >= 0 AND minutes >= 0 AND goals >= 0 AND assists >= 0 "
            "AND saves >= 0 AND xg >= 0 AND xa >= 0 AND xg_conceded >= 0",
            name="non_negative",
        ),
        CheckConstraint(DEFENSIVE_NON_NEGATIVE, name="defensive_non_negative"),
        CheckConstraint("minutes <= appearances * 120", name="minutes_fit_appearances"),
    )


class PlayerSeasonTotals(Base):
    """A player's season totals as a source reports them, with no club split.

    For past seasons, where the source gives one total per player and season
    (FPL's history) rather than match-level data. A field the source didn't
    track that season is null, never 0. The current season lives in
    player_season_stats, split by club.
    """

    __tablename__ = "player_season_totals"

    id: Mapped[int] = mapped_column(primary_key=True)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id", ondelete="CASCADE"))
    season_id: Mapped[int] = mapped_column(ForeignKey("seasons.id", ondelete="CASCADE"))
    source: Mapped[str] = mapped_column(String(32))

    minutes: Mapped[int] = mapped_column(Integer)
    starts: Mapped[int | None] = mapped_column(Integer)
    goals: Mapped[int | None] = mapped_column(Integer)
    assists: Mapped[int | None] = mapped_column(Integer)
    xg: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    xa: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    xg_conceded: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    saves: Mapped[int | None] = mapped_column(Integer)
    tackles: Mapped[int | None] = mapped_column(Integer)
    cbi: Mapped[int | None] = mapped_column(Integer)
    recoveries: Mapped[int | None] = mapped_column(Integer)
    goals_conceded: Mapped[int | None] = mapped_column(Integer)
    clean_sheets: Mapped[int | None] = mapped_column(Integer)
    penalties_saved: Mapped[int | None] = mapped_column(Integer)

    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    player: Mapped[Player] = relationship()
    season: Mapped[Season] = relationship()

    __table_args__ = (
        UniqueConstraint(
            "player_id", "season_id", "source", name="uq_player_season_totals_player_season_source"
        ),
        Index("ix_player_season_totals_season", "season_id"),
        CheckConstraint(
            "minutes >= 0 AND goals >= 0 AND assists >= 0 AND saves >= 0 "
            "AND xg >= 0 AND xa >= 0 AND xg_conceded >= 0 AND " + DEFENSIVE_NON_NEGATIVE,
            name="non_negative",
        ),
    )


class SourceSnapshot(Base):
    """One downloaded version of a bulk dataset, so every row loaded from it
    can be traced to the exact files used.

    `version` is the SHA-256 of the sorted per-file SHA-256s, so the same files
    always give the same version.
    """

    __tablename__ = "source_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(32))  # "transfermarkt"
    dataset: Mapped[str] = mapped_column(String(128))  # "dcaribou/transfermarkt-datasets"
    version: Mapped[str] = mapped_column(String(64))
    files: Mapped[dict] = mapped_column(JSONB)  # {file: {sha256, etag, last_modified, url}}
    upstream_commit: Mapped[str | None] = mapped_column(String(40))
    built_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Latest dated record in the files (e.g. the last valuation): how current the data is.
    data_through: Mapped[date | None] = mapped_column(Date)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("source", "version", name="uq_source_snapshots_source_version"),
    )


class PlayerMarketValue(Base):
    """A market value the source published for a player on a date (EUR, as given).

    Club and league are the source's own labels at that date (the player may
    have been outside the Premier League), not links to our clubs.
    """

    __tablename__ = "player_market_values"

    id: Mapped[int] = mapped_column(primary_key=True)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id", ondelete="CASCADE"))
    source: Mapped[str] = mapped_column(String(32))
    valued_on: Mapped[date] = mapped_column(Date)
    value_eur: Mapped[int] = mapped_column(BigInteger)
    club_name: Mapped[str | None] = mapped_column(String(128))
    competition_id: Mapped[str | None] = mapped_column(String(16))  # e.g. "GB1"
    snapshot_id: Mapped[int] = mapped_column(ForeignKey("source_snapshots.id"))
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    player: Mapped[Player] = relationship()
    snapshot: Mapped[SourceSnapshot] = relationship()

    __table_args__ = (
        UniqueConstraint(
            "player_id", "source", "valued_on", name="uq_player_market_values_player_source_date"
        ),
        CheckConstraint("value_eur >= 0", name="non_negative"),
    )


class PlayerContract(Base):
    """The player's current contract, as the source reported it in a snapshot.

    `signed_on` is the later of `joined_on` and `renewed_on`: on or after the
    real signing date, so "signed on or before D" never claims a contract was
    known earlier than it was. Null when the source gives neither date (the
    bulk dataset), and then the expiry can't be dated.
    """

    __tablename__ = "player_contracts"

    id: Mapped[int] = mapped_column(primary_key=True)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id", ondelete="CASCADE"))
    source: Mapped[str] = mapped_column(String(32))
    expires_on: Mapped[date] = mapped_column(Date)
    club_name: Mapped[str | None] = mapped_column(String(128))  # the source's club at that time
    joined_on: Mapped[date | None] = mapped_column(Date)  # joined the club
    renewed_on: Mapped[date | None] = mapped_column(Date)  # last contract renewal
    signed_on: Mapped[date | None] = mapped_column(Date)  # max(joined_on, renewed_on)
    snapshot_id: Mapped[int] = mapped_column(ForeignKey("source_snapshots.id"))
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    player: Mapped[Player] = relationship()
    snapshot: Mapped[SourceSnapshot] = relationship()

    __table_args__ = (
        UniqueConstraint("player_id", "source", name="uq_player_contracts_player_source"),
        CheckConstraint(
            "signed_on IS NULL OR (signed_on >= joined_on OR joined_on IS NULL)"
            " AND (signed_on >= renewed_on OR renewed_on IS NULL)",
            name="signed_after_joined_and_renewed",
        ),
    )


class PlayerContractSnapshot(Base):
    """A player's contract as the source showed it on `captured_on`: one row per
    profiles run, never overwritten, so the contract on record at a past date
    can be read back (the latest capture on or before it).

    `player_contracts` holds only the current contract, so it can't say what
    was known at a past date; the valuation features read this table instead.
    """

    __tablename__ = "player_contract_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id", ondelete="CASCADE"))
    source: Mapped[str] = mapped_column(String(32))
    captured_on: Mapped[date] = mapped_column(Date)  # the day the profile was fetched
    expires_on: Mapped[date] = mapped_column(Date)
    club_name: Mapped[str | None] = mapped_column(String(128))
    joined_on: Mapped[date | None] = mapped_column(Date)
    renewed_on: Mapped[date | None] = mapped_column(Date)
    signed_on: Mapped[date | None] = mapped_column(Date)
    snapshot_id: Mapped[int] = mapped_column(ForeignKey("source_snapshots.id"))
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "player_id",
            "source",
            "captured_on",
            name="uq_player_contract_snapshots_player_source_day",
        ),
        CheckConstraint("signed_on IS NULL OR signed_on <= captured_on", name="signed_by_capture"),
    )


class PlayerPosition(Base):
    """The source's detailed position for a player: main position and the
    others they're listed at (Transfermarkt profiles). Current only; the
    snapshot says when it was fetched."""

    __tablename__ = "player_positions"

    id: Mapped[int] = mapped_column(primary_key=True)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id", ondelete="CASCADE"))
    source: Mapped[str] = mapped_column(String(32))
    main_position: Mapped[str] = mapped_column(String(64))  # e.g. "Left-Back"
    other_positions: Mapped[list] = mapped_column(JSONB)  # e.g. ["Left Midfield"]
    snapshot_id: Mapped[int] = mapped_column(ForeignKey("source_snapshots.id"))
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    snapshot: Mapped[SourceSnapshot] = relationship()

    __table_args__ = (
        UniqueConstraint("player_id", "source", name="uq_player_positions_player_source"),
    )


class MatchRun(Base):
    """One run of the identity matcher for a source dataset, with its settings and counts."""

    __tablename__ = "match_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(32))  # "transfermarkt"
    dataset: Mapped[str] = mapped_column(String(128))  # "felipeall/transfermarkt-api"
    snapshot_id: Mapped[int | None] = mapped_column(ForeignKey("source_snapshots.id"))
    matcher_version: Mapped[str] = mapped_column(String(16))
    settings: Mapped[dict] = mapped_column(JSONB)  # threshold, margin, alias-table hash
    counts: Mapped[dict] = mapped_column(JSONB)  # in scope, matched by method, unmatched by reason
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class UnmatchedRecord(Base):
    """A record the matcher could not link, with its candidates and the reason.

    `side` is "source_record" (a source's player with none of ours) or
    "our_player" (one of ours with no record in that source). A row is open
    while `last_seen_run_id` is the latest run for its (source, dataset); it is
    kept as history after it resolves.
    """

    __tablename__ = "unmatched_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(32))
    dataset: Mapped[str] = mapped_column(String(128))
    # "<side>:<external_id>:<player_id>", so a missing id still makes a unique key.
    record_key: Mapped[str] = mapped_column(String(128))
    side: Mapped[str] = mapped_column(String(16))
    external_id: Mapped[str | None] = mapped_column(String(64))
    player_id: Mapped[int | None] = mapped_column(ForeignKey("players.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    birth_date: Mapped[date | None] = mapped_column(Date)
    club_name: Mapped[str | None] = mapped_column(String(128))
    reason: Mapped[str] = mapped_column(String(32))
    candidates: Mapped[list] = mapped_column(JSONB)
    first_seen_run_id: Mapped[int] = mapped_column(ForeignKey("match_runs.id"))
    last_seen_run_id: Mapped[int] = mapped_column(ForeignKey("match_runs.id"))

    __table_args__ = (
        UniqueConstraint(
            "source", "dataset", "record_key", name="uq_unmatched_records_source_dataset_key"
        ),
        CheckConstraint("side IN ('source_record', 'our_player')", name="side"),
    )


class PlayerMatchDecision(Base):
    """An operator's decision about a link. Append-only: a change supersedes the old row.

    link: this external id is this player. reject: never link this pair.
    no_match: this external id (or this player) has no counterpart; stop queueing it.
    The matcher only reads this table.
    """

    __tablename__ = "player_match_decisions"

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(32))
    external_id: Mapped[str | None] = mapped_column(String(64))
    player_id: Mapped[int | None] = mapped_column(ForeignKey("players.id", ondelete="CASCADE"))
    decision: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str] = mapped_column(String(500))
    decided_by: Mapped[str] = mapped_column(String(100))
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    superseded_by: Mapped[int | None] = mapped_column(ForeignKey("player_match_decisions.id"))

    __table_args__ = (
        CheckConstraint("decision IN ('link', 'reject', 'no_match')", name="decision"),
        CheckConstraint(
            "(decision = 'no_match' AND (external_id IS NULL) <> (player_id IS NULL))"
            " OR (decision <> 'no_match' AND external_id IS NOT NULL AND player_id IS NOT NULL)",
            name="ids",
        ),
        CheckConstraint("length(trim(reason)) > 0", name="reason"),
        # One active link or no_match per external id, and per player, in a source.
        Index(
            "uq_player_match_decisions_active_external",
            "source",
            "external_id",
            unique=True,
            postgresql_where=text("superseded_by IS NULL AND decision <> 'reject'"),
        ),
        Index(
            "uq_player_match_decisions_active_player",
            "source",
            "player_id",
            unique=True,
            postgresql_where=text("superseded_by IS NULL AND decision <> 'reject'"),
        ),
        Index(
            "uq_player_match_decisions_active_reject",
            "source",
            "external_id",
            "player_id",
            unique=True,
            postgresql_where=text("superseded_by IS NULL AND decision = 'reject'"),
        ),
    )


VALUATION_VARIANTS = ("no_prev", "with_prev")


class ValuationModel(Base):
    """One trained market-value model: what it saw, how it was chosen, how it
    scored, and the model itself (stored here so it can't drift from its row).

    Training twice on the same rows gives the same `data_fingerprint` and
    `artifact_sha256`, so a re-run finds this row instead of adding one.
    """

    __tablename__ = "valuation_models"

    id: Mapped[int] = mapped_column(primary_key=True)
    version: Mapped[str] = mapped_column(String(64), unique=True)  # "no_prev-20261130-1a2b3c4d"
    variant: Mapped[str] = mapped_column(String(16))
    algorithm: Mapped[str] = mapped_column(String(16))  # "xgboost"
    library_versions: Mapped[dict] = mapped_column(JSONB)
    features: Mapped[list] = mapped_column(JSONB)  # the ordered columns the model sees
    train_seasons: Mapped[list] = mapped_column(JSONB)
    validate_seasons: Mapped[list] = mapped_column(JSONB)
    test_seasons: Mapped[list] = mapped_column(JSONB)
    snapshot_rule: Mapped[dict] = mapped_column(JSONB)  # snapshot date, target window, minutes
    data_fingerprint: Mapped[str] = mapped_column(String(64))  # SHA-256 of the matrices
    params: Mapped[dict] = mapped_column(JSONB)  # the chosen settings
    search: Mapped[list] = mapped_column(JSONB)  # every grid point with its validate score
    best_iteration: Mapped[int] = mapped_column(Integer)
    seed: Mapped[int] = mapped_column(Integer)
    metrics: Mapped[dict] = mapped_column(JSONB)  # validate and test, model and baselines
    row_counts: Mapped[dict] = mapped_column(JSONB)  # rows per split, skips, missing shares
    passed: Mapped[bool] = mapped_column(Boolean)  # beat its baseline on test
    artifact: Mapped[bytes] = mapped_column(LargeBinary)  # XGBoost JSON model
    artifact_sha256: Mapped[str] = mapped_column(String(64))
    git_commit: Mapped[str | None] = mapped_column(String(40))
    git_dirty: Mapped[bool | None] = mapped_column(Boolean)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    trained_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(
            "variant IN (" + ", ".join(f"'{v}'" for v in VALUATION_VARIANTS) + ")", name="variant"
        ),
        CheckConstraint("is_active = false OR passed", name="active_only_if_passed"),
        UniqueConstraint("variant", "artifact_sha256", name="uq_valuation_models_variant_artifact"),
        # At most one active model per variant.
        Index(
            "uq_valuation_models_active_variant",
            "variant",
            unique=True,
            postgresql_where=text("is_active"),
        ),
    )


class ValuationPrediction(Base):
    """A model's estimate for a player from one season's features, with the
    valuations it is compared with.

    split "test": the season the model was scored on (has an actual value).
    split "inference": a current player with no actual value in the window.
    The bargain signal (predicted minus current value) is set only for players
    in the current season, and `current_valued_on` says how fresh that value is.
    """

    __tablename__ = "valuation_predictions"

    id: Mapped[int] = mapped_column(primary_key=True)
    model_id: Mapped[int] = mapped_column(ForeignKey("valuation_models.id", ondelete="CASCADE"))
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id", ondelete="CASCADE"))
    season_id: Mapped[int] = mapped_column(ForeignKey("seasons.id", ondelete="CASCADE"))
    snapshot_date: Mapped[date] = mapped_column(Date)
    split: Mapped[str] = mapped_column(String(16))
    features: Mapped[dict] = mapped_column(JSONB)  # the exact inputs used
    predicted_value_eur: Mapped[int] = mapped_column(BigInteger)
    actual_value_id: Mapped[int | None] = mapped_column(
        ForeignKey("player_market_values.id", ondelete="CASCADE")
    )
    actual_value_eur: Mapped[int | None] = mapped_column(BigInteger)
    current_value_id: Mapped[int | None] = mapped_column(
        ForeignKey("player_market_values.id", ondelete="CASCADE")
    )
    current_value_eur: Mapped[int | None] = mapped_column(BigInteger)
    current_valued_on: Mapped[date | None] = mapped_column(Date)
    bargain_eur: Mapped[int | None] = mapped_column(BigInteger)  # predicted - current
    bargain_log: Mapped[float | None] = mapped_column(Double)  # log(predicted / current)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "model_id",
            "player_id",
            "season_id",
            name="uq_valuation_predictions_model_player_season",
        ),
        CheckConstraint("split IN ('test', 'inference')", name="split"),
        CheckConstraint(
            "(bargain_eur IS NULL) = (current_value_id IS NULL)", name="bargain_needs_current"
        ),
        Index("ix_valuation_predictions_player", "player_id"),
    )


STYLE_DIMENSIONS = 5  # app/similarity/vectors.py METRICS


class StyleVectorVersion(Base):
    """One build of the style vectors: its settings, the per-position reference
    statistics used to normalise, and a fingerprint of the inputs. Immutable;
    a rebuild with changed inputs adds a new version and makes it current."""

    __tablename__ = "style_vector_versions"

    id: Mapped[int] = mapped_column(primary_key=True)
    built_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    is_current: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    builder_version: Mapped[str] = mapped_column(String(16))
    window_seasons: Mapped[list] = mapped_column(JSONB)  # e.g. ["2025-26", "2026-27"]
    metrics: Mapped[list] = mapped_column(JSONB)  # the ordered vector dimensions
    weights: Mapped[dict] = mapped_column(JSONB)  # {position: [weight per dimension]}
    clip: Mapped[float] = mapped_column(Double)
    min_minutes: Mapped[int] = mapped_column(Integer)
    reference: Mapped[dict] = mapped_column(JSONB)  # {position: {metric: {mean, sd, n}}}
    input_fingerprint: Mapped[str] = mapped_column(String(64), unique=True)
    counts: Mapped[dict] = mapped_column(JSONB)  # vectors per position, skips by reason

    __table_args__ = (
        Index(
            "uq_style_vector_versions_current",
            "is_current",
            unique=True,
            postgresql_where=text("is_current"),
        ),
    )


class PlayerStyleVector(Base):
    """A player's style in one build: per-90 rates over the window, their
    clipped, weighted z-scores within the position group, and that vector."""

    __tablename__ = "player_style_vectors"

    id: Mapped[int] = mapped_column(primary_key=True)
    version_id: Mapped[int] = mapped_column(
        ForeignKey("style_vector_versions.id", ondelete="CASCADE")
    )
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id", ondelete="CASCADE"))
    position: Mapped[Position] = mapped_column(
        Enum(
            Position,
            name="player_position",
            values_callable=lambda e: [m.value for m in e],
            create_type=False,
        )
    )
    minutes_window: Mapped[int] = mapped_column(Integer)
    minutes_current: Mapped[int] = mapped_column(Integer)  # this season's share of the window
    per90: Mapped[dict] = mapped_column(JSONB)
    z: Mapped[dict] = mapped_column(JSONB)  # weighted, clipped z-scores
    embedding: Mapped[list[float]] = mapped_column(VECTOR(STYLE_DIMENSIONS))

    __table_args__ = (
        UniqueConstraint("version_id", "player_id", name="uq_player_style_vectors_version_player"),
        # Exact search: a filtered scan over one build's ~300 vectors. No ANN
        # index (approximate, and loses recall under filters) until a build
        # exceeds ~10k vectors.
        Index("ix_player_style_vectors_version_position", "version_id", "position"),
    )


class StyleArchetypeFit(Base):
    """One fit of playstyle archetypes over one style build
    (app/similarity/archetypes.py): its settings, per-group metrics against
    the bars, and whether it passed. Immutable; at most one is active, and
    only a passing fit can be."""

    __tablename__ = "style_archetype_fits"

    id: Mapped[int] = mapped_column(primary_key=True)
    fitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    vector_version_id: Mapped[int] = mapped_column(
        ForeignKey("style_vector_versions.id", ondelete="RESTRICT")
    )
    previous_fit_id: Mapped[int | None] = mapped_column(
        ForeignKey("style_archetype_fits.id", ondelete="RESTRICT")
    )
    settings: Mapped[dict] = mapped_column(JSONB)  # algorithm, K per group, bars, seed
    metrics: Mapped[dict] = mapped_column(JSONB)  # per group: silhouette, ARI, sizes, passed...
    passed: Mapped[bool] = mapped_column(Boolean)  # at least one group passed
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True)

    __table_args__ = (
        Index(
            "uq_style_archetype_fits_active",
            "is_active",
            unique=True,
            postgresql_where=text("is_active"),
        ),
        CheckConstraint("NOT is_active OR passed", name="active_needs_pass"),
    )


class StyleArchetype(Base):
    """One archetype of a fit: its centroid (z-scores and per-90s), size and
    deterministic name. `lineage_id` is the archetype's identity across fits;
    operator names attach to it. `in_use` is false when its group failed the
    fit's bars, so the engine never assigns it."""

    __tablename__ = "style_archetypes"

    id: Mapped[int] = mapped_column(primary_key=True)
    fit_id: Mapped[int] = mapped_column(ForeignKey("style_archetype_fits.id", ondelete="CASCADE"))
    position: Mapped[Position] = mapped_column(
        Enum(
            Position,
            name="player_position",
            values_callable=lambda e: [m.value for m in e],
            create_type=False,
        )
    )
    ordinal: Mapped[int] = mapped_column(Integer)
    lineage_id: Mapped[int] = mapped_column(Integer)
    centroid_z: Mapped[dict] = mapped_column(JSONB)
    centroid_per90: Mapped[dict] = mapped_column(JSONB)
    size: Mapped[int] = mapped_column(Integer)
    default_name: Mapped[str] = mapped_column(String(80))
    distinctive: Mapped[list] = mapped_column(JSONB)  # [{metric, z, per90}] by |z|
    in_use: Mapped[bool] = mapped_column(Boolean)

    __table_args__ = (
        UniqueConstraint("fit_id", "position", "ordinal", name="uq_style_archetypes_fit_ordinal"),
        UniqueConstraint("fit_id", "lineage_id", name="uq_style_archetypes_fit_lineage"),
        Index("ix_style_archetypes_lineage", "lineage_id"),
    )


class StyleArchetypeName(Base):
    """An operator's name for an archetype lineage. Append-only: the newest
    row wins, older ones are kept. Display only; never changes a score."""

    __tablename__ = "style_archetype_names"

    id: Mapped[int] = mapped_column(primary_key=True)
    lineage_id: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(40))
    reason: Mapped[str] = mapped_column(String(500))
    decided_by: Mapped[str] = mapped_column(String(100))
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        CheckConstraint("length(btrim(name)) > 0", name="name_not_blank"),
        CheckConstraint("length(btrim(reason)) > 0", name="reason_not_blank"),
        Index("ix_style_archetype_names_lineage", "lineage_id", "id"),
    )


# ---------- Scouting reports (written by Claude, numbers checked by app/reports) ----------

# The engine's slots (app/engines/config.py SLOTS; tests/test_report_tables.py
# checks they match). Repeated here because config imports this module.
REPORT_SLOTS = ("GK", "CB", "LB", "RB", "DM", "CM", "AM", "LW", "RW", "ST")
SCOUT_ROLES = ("scout", "operator")  # app/auth.py ROLES

# What happened to one draft. Only "passed" drafts become a ScoutingReport.
VALIDATION_STATUSES = (
    "passed",  # every number grounded in the supplied facts
    "unvalidated",  # a schema-valid draft not yet checked (before the validator exists)
    "rejected",  # parsed, but the validator rejected at least one claim
    "refused",  # stop_reason "refusal"
    "truncated",  # stop_reason "max_tokens"
    "unparseable",  # no output matching the schema
    "api_error",  # the API call itself failed (no draft)
)

# Why the validator rejected something in a draft (app/reports/validate.py).
REJECTION_CODES = (
    "bad_shape",  # lengths, empty text, or disallowed text (URLs, markup)
    "number_in_words",  # "three", "half", ...
    "date_in_prose",  # dates and seasons are never written by the model
    "unclaimed_number",  # a number in the prose with no matching claim
    "claim_not_in_prose",  # a claim whose text isn't in the prose
    "quote_not_found",  # a claim's quote isn't in the prose
    "unknown_field",  # the claim cites a field that wasn't supplied (or isn't numeric)
    "text_value_mismatch",  # the written text doesn't parse to the claimed value
    "value_mismatch",  # the value isn't the field's value within tolerance
    "too_precise",  # more decimals than the field has
    "too_coarse",  # fewer decimals than the field allows
    "wrong_scale",  # a unit or scale the field doesn't allow (e.g. € on a percentile)
    "wrong_sign",  # a gap written with the wrong sign
    "wrong_subject",  # a number quoted about the wrong player (e.g. the style match)
)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


class ReportAttempt(Base):
    """One call to Claude for one player and need, made for a signed-in scout,
    and what the validator decided about the draft.

    Every call is kept (passed or not): it's the audit trail, and the per-scout
    rate limits count these rows. A generation is at most two attempts sharing
    a `generation_id`: the first, and one retry naming the first's failures.
    `user_sub` is the Better Auth user id from the verified JWT (apps/web owns
    that table, so there is no foreign key to it).
    """

    __tablename__ = "report_attempts"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    generation_id: Mapped[str] = mapped_column(String(36))  # UUID shared by attempt 1 and 2
    attempt_number: Mapped[int] = mapped_column(Integer)
    user_sub: Mapped[str] = mapped_column(String(255))
    user_role: Mapped[str] = mapped_column(String(16))
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id", ondelete="CASCADE"))
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id", ondelete="CASCADE"))
    slot: Mapped[str] = mapped_column(String(2))
    facts_hash: Mapped[str] = mapped_column(String(64))  # the data version Claude saw
    config_version: Mapped[str] = mapped_column(String(12))
    as_of: Mapped[date] = mapped_column(Date)
    prompt_version: Mapped[str] = mapped_column(String(16))
    schema_version: Mapped[int] = mapped_column(Integer)
    model_requested: Mapped[str] = mapped_column(String(64))
    model_served: Mapped[str | None] = mapped_column(String(64))  # None only on api_error
    validation_status: Mapped[str] = mapped_column(String(16))
    # none_as_null: None must be SQL NULL (not JSON null) for the draft check to hold.
    draft: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))  # kept for audit
    error_detail: Mapped[str | None] = mapped_column(String(500))  # api_error/refusal summary
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    rejected_claims: Mapped[list["ReportRejectedClaim"]] = relationship(
        back_populates="attempt", cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        CheckConstraint("attempt_number IN (1, 2)", name="attempt_number"),
        CheckConstraint(_in("slot", REPORT_SLOTS), name="slot"),
        CheckConstraint(_in("user_role", SCOUT_ROLES), name="user_role"),
        CheckConstraint(_in("validation_status", VALIDATION_STATUSES), name="validation_status"),
        CheckConstraint(
            "(model_served IS NULL) = (validation_status = 'api_error')", name="model_served"
        ),
        CheckConstraint(
            "validation_status NOT IN ('passed', 'rejected', 'unvalidated')"
            " OR (draft IS NOT NULL AND jsonb_typeof(draft) = 'object')",
            name="draft_when_validated",
        ),
        UniqueConstraint(
            "generation_id", "attempt_number", name="uq_report_attempts_generation_attempt"
        ),
        # Lets scouting_reports require, by foreign key, that its attempt passed.
        UniqueConstraint("id", "validation_status", name="uq_report_attempts_id_status"),
        Index("ix_report_attempts_user_created", "user_sub", "created_at"),
        # The unvalidated-draft cache: at most one per report key.
        Index(
            "uq_report_attempts_unvalidated_key",
            "player_id",
            "club_id",
            "slot",
            "facts_hash",
            "model_requested",
            "prompt_version",
            "schema_version",
            unique=True,
            postgresql_where=text("validation_status = 'unvalidated'"),
        ),
        Index("ix_report_attempts_created", "created_at"),
    )


class ReportRejectedClaim(Base):
    """One thing the validator rejected in a draft: which rule, which field (if
    the problem is a claim), what the model wrote, and what the field holds."""

    __tablename__ = "report_rejected_claims"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    attempt_id: Mapped[int] = mapped_column(ForeignKey("report_attempts.id", ondelete="CASCADE"))
    code: Mapped[str] = mapped_column(String(32))
    field: Mapped[str | None] = mapped_column(String(128))  # None for prose-level problems
    written_text: Mapped[str | None] = mapped_column(String(64))  # e.g. "65th"
    claimed_value: Mapped[float | None] = mapped_column(Double)
    expected_value: Mapped[float | None] = mapped_column(Double)  # the supplied fact
    offending_text: Mapped[str] = mapped_column(String(600))  # the quote or prose fragment
    detail: Mapped[str] = mapped_column(String(500))

    attempt: Mapped[ReportAttempt] = relationship(back_populates="rejected_claims")

    __table_args__ = (
        CheckConstraint(_in("code", REJECTION_CODES), name="code"),
        Index("ix_report_rejected_claims_attempt", "attempt_id"),
    )


class ScoutingReport(Base):
    """A validated report for one player and need, cached by everything that
    could change it: the facts (`facts_hash`, the data version), the model, the
    prompt and the output schema. `facts` is exactly what Claude saw, so every
    number in `report` traces to it. Rows are never updated; new data or a new
    prompt makes a new row.
    """

    __tablename__ = "scouting_reports"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id", ondelete="CASCADE"))
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id", ondelete="CASCADE"))
    slot: Mapped[str] = mapped_column(String(2))
    facts_hash: Mapped[str] = mapped_column(String(64))
    facts: Mapped[dict] = mapped_column(JSONB)
    config_version: Mapped[str] = mapped_column(String(12))
    as_of: Mapped[date] = mapped_column(Date)
    prompt_version: Mapped[str] = mapped_column(String(16))
    schema_version: Mapped[int] = mapped_column(Integer)
    model_requested: Mapped[str] = mapped_column(String(64))
    model_served: Mapped[str] = mapped_column(String(64))
    # Always "passed": with attempt_id it must match a passed attempt (foreign key).
    validation_status: Mapped[str] = mapped_column(String(16), server_default=text("'passed'"))
    attempt_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    report: Mapped[dict] = mapped_column(JSONB)  # the validated draft
    created_by: Mapped[str] = mapped_column(String(255))  # user_sub of the scout who generated it
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        CheckConstraint(_in("slot", REPORT_SLOTS), name="slot"),
        CheckConstraint("validation_status = 'passed'", name="validation_status"),
        ForeignKeyConstraint(
            ["attempt_id", "validation_status"],
            ["report_attempts.id", "report_attempts.validation_status"],
            name="fk_scouting_reports_attempt_passed",
        ),
        UniqueConstraint(
            "player_id",
            "club_id",
            "slot",
            "facts_hash",
            "model_requested",
            "prompt_version",
            "schema_version",
            name="uq_scouting_reports_cache_key",
        ),
    )
