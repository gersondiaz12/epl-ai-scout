"""Response models. apps/web mirrors these in apps/web/lib/types.ts."""

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models import Position


class SeasonOut(BaseModel):
    label: str
    start_date: date
    end_date: date
    per90_min_minutes: int


class TopScorer(BaseModel):
    player_id: int
    name: str
    goals: int


class ClubSummaryOut(BaseModel):
    slug: str
    name: str
    short_name: str
    ground: str | None
    city: str | None
    promoted: bool
    squad_size: int
    average_age: float | None
    top_scorer: TopScorer | None


class Per90(BaseModel):
    """Rates per 90 minutes; null when the player is under the minutes threshold."""

    ga: float | None
    xg: float | None
    xa: float | None
    saves: float | None
    xg_conceded: float | None


class SquadPlayerOut(BaseModel):
    player_id: int
    name: str
    position: Position
    age: int | None
    is_current_club: bool
    appearances: int
    minutes: int
    goals: int
    assists: int
    per90: Per90


class ClubOut(BaseModel):
    slug: str
    name: str
    short_name: str
    ground: str | None
    city: str | None
    promoted: bool
    season: str
    per90_min_minutes: int
    squad: list[SquadPlayerOut]


class ClubRef(BaseModel):
    slug: str
    name: str
    short_name: str
    city: str | None


class ClubSeasonTotals(BaseModel):
    club: ClubRef
    is_current_club: bool
    appearances: int
    minutes: int
    goals: int
    assists: int


class SeasonTotals(BaseModel):
    appearances: int
    minutes: int
    goals: int
    assists: int


class PercentileRow(BaseModel):
    key: str
    label: str
    per90: float
    percentile: float
    higher_is_better: bool


class Percentiles(BaseModel):
    pool_size: int
    min_minutes: int
    rows: list[PercentileRow] | None  # null when the player is under min_minutes


class MarketValueOut(BaseModel):
    """The latest market value the source published (EUR, as given)."""

    value_eur: int
    valued_on: date
    source: str  # "transfermarkt"


class ValuationOut(BaseModel):
    """The active valuation model's estimate (app/valuation), from one stored
    prediction row. Every field is null when unavailable_reason is set, except
    the model fields when a model exists."""

    model_version: str | None
    feature_season: str | None  # the season whose stats the estimate is built from
    estimate_for: date | None  # the snapshot date the estimate is for
    # Median absolute error of the model on its test season, for this position.
    typical_error: float | None
    typical_error_rows: int | None  # test-season players of this position
    predicted_value_eur: int | None
    current_value_eur: int | None  # the Transfermarkt value the gap is measured against
    current_valued_on: date | None
    gap_eur: int | None  # predicted minus current; positive: the model values them higher
    unavailable_reason: (
        Literal["no_active_model", "under_270_minutes", "no_completed_season", "no_market_value"]
        | None
    )


class PlayerOut(BaseModel):
    id: int
    name: str
    display_name: str
    birth_date: date | None
    age: int | None
    position: Position
    season: str
    club: ClubRef
    totals: SeasonTotals
    by_club: list[ClubSeasonTotals]
    per90: Per90
    percentiles: Percentiles
    market_value: MarketValueOut | None  # null when no value is linked
    valuation: ValuationOut  # headline: the with_prev model
    valuation_stats_only: ValuationOut  # the no_prev model: stats, age and position only


class InFormPlayerOut(BaseModel):
    rank: int  # shared when form is equal; minutes order the tie
    player_id: int
    name: str
    position: Position
    club: ClubRef
    form: float
    appearances: int
    minutes: int
    goals: int
    assists: int
    per90: Per90


class InFormOut(BaseModel):
    season: str
    min_minutes: int
    pool_size: int  # players ranked: at least min_minutes and a form figure
    without_form: int  # players with min_minutes but no form figure, so not ranked
    form_updated_at: datetime | None  # when the ranked players' form was ingested
    players: list[InFormPlayerOut]


class PositionPlayerOut(BaseModel):
    player_id: int
    name: str
    club: ClubRef
    appearances: int
    minutes: int
    per90: Per90  # null rates under min_minutes


class PositionOut(BaseModel):
    season: str
    position: Position
    min_minutes: int
    players: list[PositionPlayerOut]  # most minutes first


class PlayerSearchRow(BaseModel):
    player_id: int
    name: str
    position: Position
    age: int | None
    club: ClubRef  # current club; totals span every club this season
    appearances: int
    minutes: int
    goals: int
    assists: int


class PlayerSearchOut(BaseModel):
    season: str
    total: int  # all matches; `players` holds the first `limit`
    # Left out only because an age filter is set and FPL has no birth date for them.
    unknown_age_excluded: int
    players: list[PlayerSearchRow]  # best match first, then most minutes


class PlayerArchetypeOut(BaseModel):
    """A player's playstyle archetype in the active fit: the nearest in-use
    centroid in their group to their current style vector."""

    fit_id: int
    lineage_id: int
    name: str  # the newest operator name, else the deterministic default
    group: str  # FPL group
    distance: float  # from the player's vector to the centroid, z units
    of: int  # archetypes in use in the group


# no_active_fit: no fit is active; no_style_vector: no vector in the current
# build (goalkeepers, under the minutes bar); no_archetypes: the group failed the fit.
ArchetypeMissing = Literal["no_active_fit", "no_style_vector", "no_archetypes"]


class StyleProfile(BaseModel):
    """A player's style vector inputs in one build."""

    minutes_window: int  # minutes over the window seasons
    minutes_current: int  # of which this season
    per90: dict[str, float]  # metric -> rate per 90 over the window
    z: dict[str, float]  # metric -> clipped, weighted z-score within the position group


class SimilarPlayerOut(BaseModel):
    player_id: int
    name: str
    position: Position
    age: int | None
    club: ClubRef
    distance: float  # Euclidean distance between style vectors; smaller is more alike
    # Share (0-100) of the pool whose style is further from the player's than
    # this one is: app.metrics.percentile of the distance, lower being closer.
    similarity: float
    style: StyleProfile


class SimilarPlayersOut(BaseModel):
    player_id: int
    position: Position
    version_id: int | None  # the style-vector build the answer comes from
    built_at: datetime | None
    window_seasons: list[str]
    metrics: list[str]  # vector dimensions, in order
    min_minutes: int  # window minutes needed for a vector
    style: StyleProfile | None  # the player's own vector inputs
    players: list[SimilarPlayerOut]  # nearest first
    # Same-position players with a vector in this build, the player excluded:
    # what similarity is measured against (filters don't change it).
    pool_size: int
    unknown_age_excluded: int  # left out because an age filter was set and the age is unknown
    unavailable_reason: Literal["no_build", "goalkeeper", "under_min_minutes"] | None
    archetype: PlayerArchetypeOut | None  # display only; never part of similarity
    archetype_missing: ArchetypeMissing | None  # why archetype is null


class ClubRefShort(BaseModel):
    slug: str
    name: str


class NeedComponentOut(BaseModel):
    score: float | None  # 0-1; 1 = greatest need. None: not scored for this slot
    weight: float  # from app/engines/config.py NEED_WEIGHTS; 0 when not scored
    missing: str | None  # why the score is the neutral 0.5, when data is missing
    finding: str  # the raw numbers below, in words
    raw: dict[str, Any]  # the exact numbers the score was computed from


class NeedOut(BaseModel):
    slot: str  # GK, CB, LB, RB, DM, CM, AM, LW, RW, ST
    label: str
    rank: int
    score: float  # weighted mean of the component scores
    severity: Literal["high", "medium", "low", "none"]
    findings: list[str]  # biggest contribution first
    components: dict[str, NeedComponentOut]


class ClubNeedsOut(BaseModel):
    club: ClubRefShort
    as_of: date  # ages and contract expiry are measured on this date
    season: str
    config_version: str
    weights: dict[str, float]
    inputs: dict[str, date | None]  # when positions and contracts were fetched
    unslotted: dict[str, int]  # squad players with no detailed position, by FPL group
    needs: list[NeedOut]  # most needed first


class TargetComponentOut(BaseModel):
    score: float  # 0-1; 1 = best fit
    weight: float  # from app/engines/config.py TARGET_WEIGHTS
    contribution: float  # weight * score / total weight; the contributions add up to the score
    missing: str | None  # why the score is the neutral 0.5, when data is missing
    reason: str  # the raw numbers below, in words
    raw: dict[str, Any]  # the exact numbers the score was computed from


class TargetOut(BaseModel):
    rank: int
    player_id: int
    name: str
    club: ClubRefShort
    age: int | None
    minutes: int  # league minutes this season
    score: float  # weighted mean of the component scores
    ranking_note: str | None  # gap to the candidate above, or the tie-break that placed them
    components: dict[str, TargetComponentOut]


class NeedSummaryOut(BaseModel):
    rank: int
    score: float
    severity: Literal["high", "medium", "low", "none"]


class TargetArchetypesOut(BaseModel):
    """Candidates' archetypes, for display. Read beside the ranking, never
    from it: they score only through tactical_fit, when its flag is on."""

    fit_id: int | None  # None: no active fit (then players and missing are empty)
    players: dict[int, PlayerArchetypeOut]  # player id -> archetype
    missing: dict[int, ArchetypeMissing]  # candidates without one, and why


class ClubTargetsOut(BaseModel):
    club: ClubRefShort
    slot: str
    label: str
    as_of: date
    season: str
    config_version: str
    weights: dict[str, float]
    need: NeedSummaryOut  # the slot's place in the club's needs
    inputs: dict[str, Any]  # positions date, style build, valuation model, match minutes
    incumbent_level: float | None  # the club's incumbents' mean slot percentile
    successful_players: dict[str, Any]  # basis ("slot", "group", "none") and the players
    excluded: dict[str, int]  # players at the slot not ranked, by reason
    candidates_total: int
    candidates: list[TargetOut]  # best first
    archetypes: TargetArchetypesOut


class MeOut(BaseModel):
    """The caller, as the verified JWT names them."""

    sub: str  # Better Auth user id
    role: Literal["scout", "operator"]


class SnapshotStatusOut(BaseModel):
    source: str
    dataset: str
    version: str
    data_through: date | None
    retrieved_at: datetime


class ValuationModelStatusOut(BaseModel):
    version: str
    variant: str
    trained_at: datetime


class StyleBuildStatusOut(BaseModel):
    id: int
    built_at: datetime
    window_seasons: list[str]


class OperatorStatusOut(BaseModel):
    """How current the stored data is, for operators: the latest snapshot per
    source and dataset, the active valuation models and the current style build."""

    current_season: str | None
    snapshots: list[SnapshotStatusOut]
    valuation_models: list[ValuationModelStatusOut]
    style_build: StyleBuildStatusOut | None


# ---------- Operator: identity review queue ----------


class CandidateOut(BaseModel):
    """A possible counterpart the matcher considered, as it stored it. For a
    source record the candidates are our players (`player_id` set); for one of
    our players they're source records (`key` is the external id)."""

    key: str
    player_id: int | None
    name: str | None
    birth_date: date | None
    club: str | None
    score: float | None
    stage: str | None
    failed_on: str | None
    claimed_by: list[str] | None  # "ambiguous": the players competing for it


class MatchDecisionOut(BaseModel):
    id: int
    source: str
    decision: Literal["link", "reject", "no_match"]
    external_id: str | None
    player_id: int | None
    player_name: str | None
    reason: str
    decided_by: str  # "operator:<user id>" from the console, a name from the CLI
    decided_at: datetime
    active: bool
    # A withdrawal note (resolve.undo): it records who withdrew `withdraws` and why;
    # it never decides anything itself.
    withdrawal: bool
    withdraws: int | None


class UnmatchedRecordOut(BaseModel):
    id: int
    source: str
    dataset: str
    side: Literal["source_record", "our_player"]
    external_id: str | None
    player_id: int | None
    name: str
    birth_date: date | None
    club_name: str | None
    reason: str
    candidates: list[CandidateOut]
    first_seen_at: datetime | None
    last_seen_at: datetime | None
    decisions: list[MatchDecisionOut]  # active decisions about this record, newest first


class SourceQueueOut(BaseModel):
    source: str
    open: int


class UnmatchedQueueOut(BaseModel):
    sources: list[SourceQueueOut]
    source: str | None
    items: list[UnmatchedRecordOut]
    total: int
    limit: int


class MatchDecisionsOut(BaseModel):
    items: list[MatchDecisionOut]


class LinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_key: str = Field(min_length=1, max_length=64)
    reason: str = Field(min_length=1, max_length=500)


class ReasonIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=500)


# ---------- Playstyle archetypes (operator console) ----------


class ArchetypeNameOut(BaseModel):
    name: str
    reason: str
    decided_by: str
    decided_at: datetime


class ArchetypeOut(BaseModel):
    lineage_id: int  # identity across fits; operator names attach to it
    position: str  # FPL group
    ordinal: int
    name: str  # the newest operator name, else default_name
    default_name: str  # from the centroid's most distinctive metrics
    size: int
    in_use: bool  # false when the group failed the fit's checks
    centroid_z: dict[str, float]
    centroid_per90: dict[str, float]
    distinctive: list[dict[str, Any]]  # [{metric, z, per90}] by |z|
    names: list[ArchetypeNameOut]  # operator names, newest first


class ArchetypeFitOut(BaseModel):
    id: int
    fitted_at: datetime
    vector_version_id: int
    passed: bool
    is_active: bool
    metrics: dict[str, Any]  # per group: silhouette, shuffled control, ARI, sizes, passed


class ArchetypesOut(BaseModel):
    fit: ArchetypeFitOut | None  # the active fit, else the newest; None before any fit
    archetypes: list[ArchetypeOut]


class ArchetypeNameIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=40)
    reason: str = Field(min_length=1, max_length=500)
