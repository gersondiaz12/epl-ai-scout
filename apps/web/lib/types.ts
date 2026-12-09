/**
 * Response shapes from apps/api. These mirror apps/api/app/schemas.py; keep
 * the two in step. Field names stay snake_case, as the API sends them.
 */

export type Position = "GK" | "DEF" | "MID" | "FWD";

export const POSITIONS: readonly Position[] = ["GK", "DEF", "MID", "FWD"];

export const POSITION_LABELS: Record<Position, string> = {
  GK: "Goalkeepers",
  DEF: "Defenders",
  MID: "Midfielders",
  FWD: "Forwards",
};

export const POSITION_NAMES: Record<Position, string> = {
  GK: "Goalkeeper",
  DEF: "Defender",
  MID: "Midfielder",
  FWD: "Forward",
};

export type Season = {
  label: string; // "2026-27"
  start_date: string;
  end_date: string;
  per90_min_minutes: number;
};

export type ClubSummary = {
  slug: string;
  name: string;
  /** Three-letter code used as a text identity mark (no crests). */
  short_name: string;
  ground: string | null;
  city: string | null;
  promoted: boolean;
  squad_size: number;
  average_age: number | null;
  top_scorer: { player_id: number; name: string; goals: number } | null;
};

/** Rates per 90 minutes; null when the player is under the minutes threshold. */
export type Per90 = {
  ga: number | null;
  xg: number | null;
  xa: number | null;
  saves: number | null;
  xg_conceded: number | null;
};

export type SquadPlayer = {
  player_id: number;
  name: string;
  position: Position;
  age: number | null;
  /** False when the player has since left; the row holds their stats for this club. */
  is_current_club: boolean;
  appearances: number;
  minutes: number;
  goals: number;
  assists: number;
  per90: Per90;
};

export type ClubDetail = Omit<ClubSummary, "squad_size" | "average_age" | "top_scorer"> & {
  season: string;
  per90_min_minutes: number;
  squad: SquadPlayer[];
};

export type ClubRef = { slug: string; name: string; short_name: string; city: string | null };

export type SeasonTotals = {
  appearances: number;
  minutes: number;
  goals: number;
  assists: number;
};

export type PercentileRow = {
  key: string;
  label: string;
  per90: number;
  percentile: number;
  higher_is_better: boolean;
};

/** The latest market value the source published (EUR, as given). */
export type MarketValue = {
  value_eur: number;
  valued_on: string;
  source: string;
};

export type ValuationUnavailableReason =
  | "no_active_model"
  | "under_270_minutes"
  | "no_completed_season"
  | "no_market_value";

/** The active valuation model's stored estimate. Mirrors ValuationOut in app/schemas.py. */
export type Valuation = {
  model_version: string | null;
  /** The season whose stats the estimate is built from. */
  feature_season: string | null;
  /** The snapshot date the estimate is for. */
  estimate_for: string | null;
  /** Median absolute error on the model's test season, for this position (0–1). */
  typical_error: number | null;
  typical_error_rows: number | null;
  predicted_value_eur: number | null;
  /** The Transfermarkt value the gap is measured against. */
  current_value_eur: number | null;
  current_valued_on: string | null;
  /** Predicted minus current; positive means the model values the player higher. */
  gap_eur: number | null;
  unavailable_reason: ValuationUnavailableReason | null;
};

export type PlayerProfile = {
  id: number;
  name: string;
  display_name: string;
  birth_date: string | null;
  age: number | null;
  position: Position;
  season: string;
  club: ClubRef;
  totals: SeasonTotals;
  by_club: (SeasonTotals & { club: ClubRef; is_current_club: boolean })[];
  per90: Per90;
  percentiles: {
    pool_size: number;
    min_minutes: number;
    /** null when the player is under min_minutes. */
    rows: PercentileRow[] | null;
  };
  /** null when no value is linked. */
  market_value: MarketValue | null;
  /** Headline estimate: the with_prev model (stats plus last year's value). */
  valuation: Valuation;
  /** The no_prev model: stats, age and position only. */
  valuation_stats_only: Valuation;
};

export type InFormPlayer = {
  /** League rank by FPL form; equal form shares a rank, ordered by minutes. */
  rank: number;
  player_id: number;
  name: string;
  position: Position;
  club: ClubRef;
  /** FPL's form: average FPL points per match over the last 30 days. Can be negative. */
  form: number;
  appearances: number;
  minutes: number;
  goals: number;
  assists: number;
  per90: Per90;
};

export type InForm = {
  season: string;
  min_minutes: number;
  /** Players ranked: at least min_minutes this season and a form figure. */
  pool_size: number;
  /** Players with enough minutes but no form figure from FPL, so not ranked. */
  without_form: number;
  /** When the ranked players' form was ingested (ISO timestamp). */
  form_updated_at: string | null;
  players: InFormPlayer[];
};

export type PositionPlayer = {
  player_id: number;
  name: string;
  /** The player's current club; totals span every club this season. */
  club: ClubRef;
  appearances: number;
  minutes: number;
  /** null rates under min_minutes. */
  per90: Per90;
};

export type PositionGroup = {
  season: string;
  position: Position;
  min_minutes: number;
  /** Every league player in the position, most minutes first. */
  players: PositionPlayer[];
};

export type PlayerSearchRow = {
  player_id: number;
  name: string;
  position: Position;
  age: number | null;
  /** Current club; totals span every club this season. */
  club: ClubRef;
  appearances: number;
  minutes: number;
  goals: number;
  assists: number;
};

export type PlayerSearchResult = {
  season: string;
  /** All matches; `players` holds the first page. */
  total: number;
  /** Left out only because an age filter is set and FPL has no birth date for them. */
  unknown_age_excluded: number;
  /** Best match first, then most minutes. */
  players: PlayerSearchRow[];
};

export type PlayerSearchParams = {
  q: string;
  position: Position | null;
  minAge: number | null;
  maxAge: number | null;
};

/** Age bounds the API accepts for the search filter. */
export const SEARCH_AGE_MIN = 15;
export const SEARCH_AGE_MAX = 45;
export const SEARCH_LIMIT = 100;

/** A player's style-vector inputs in one build. Mirrors StyleProfile in app/schemas.py. */
export type StyleProfile = {
  /** Minutes over the window seasons. */
  minutes_window: number;
  /** Of which this season. */
  minutes_current: number;
  /** Metric -> rate per 90 over the window. */
  per90: Record<string, number>;
  /** Metric -> clipped, weighted z-score within the position group. */
  z: Record<string, number>;
};

export type SimilarPlayer = {
  player_id: number;
  name: string;
  position: Position;
  age: number | null;
  club: ClubRef;
  /** Euclidean distance between style vectors; smaller is more alike. */
  distance: number;
  /** 0–100: share of the pool whose style is further from the player's than this one. */
  similarity: number;
  style: StyleProfile;
};

export type SimilarPlayers = {
  player_id: number;
  position: Position;
  version_id: number | null;
  built_at: string | null;
  window_seasons: string[];
  metrics: string[];
  min_minutes: number;
  style: StyleProfile | null;
  /** Nearest first. */
  players: SimilarPlayer[];
  /** Same-position players with a vector in this build, the player excluded. */
  pool_size: number;
  unknown_age_excluded: number;
  unavailable_reason: "no_build" | "goalkeeper" | "under_min_minutes" | null;
  archetype: PlayerArchetype | null; // display only; never part of similarity
  archetype_missing: ArchetypeMissing | null;
};

/** A player's playstyle archetype in the active fit (app/schemas.py PlayerArchetypeOut). */
export type PlayerArchetype = {
  fit_id: number;
  lineage_id: number;
  name: string;
  group: string;
  distance: number;
  of: number; // archetypes in use in the group
};

export type ArchetypeMissing = "no_active_fit" | "no_style_vector" | "no_archetypes";

/** One component of a squad need. Mirrors NeedComponentOut in app/schemas.py. */
export type NeedComponent = {
  /** 0–1; 1 = greatest need. null: not scored for this slot (weight 0). */
  score: number | null;
  weight: number;
  /** Why the score is the neutral 0.5, when data is missing. */
  missing: string | null;
  /** The raw numbers below, in words. */
  finding: string;
  raw: Record<string, unknown>;
};

/** The needs engine's position slots, in its order. Mirrors config.SLOTS. */
export const SLOTS = ["GK", "CB", "LB", "RB", "DM", "CM", "AM", "LW", "RW", "ST"] as const;

export type Need = {
  slot: (typeof SLOTS)[number];
  label: string;
  rank: number;
  score: number;
  severity: "high" | "medium" | "low" | "none";
  /** Biggest contribution first. */
  findings: string[];
  components: Record<"depth" | "age" | "concentration" | "contract" | "incumbent_quality", NeedComponent>;
};

export type ClubNeeds = {
  club: { slug: string; name: string };
  as_of: string;
  season: string;
  config_version: string;
  weights: Record<string, number>;
  inputs: Record<string, string | null>;
  /** Squad players with no detailed position, by FPL group. */
  unslotted: Record<string, number>;
  /** Most needed first. */
  needs: Need[];
};

/** One component of a target's fit. Mirrors TargetComponentOut in app/schemas.py. */
export type TargetComponent = {
  /** 0–1; 1 = best fit. */
  score: number;
  weight: number;
  /** weight × score ÷ total weight: the contributions add up to the candidate's score. */
  contribution: number;
  /** Why the score is the neutral 0.5, when data is missing. */
  missing: string | null;
  /** The raw numbers, in words. */
  reason: string;
  raw: Record<string, unknown>;
};

export type Target = {
  rank: number;
  player_id: number;
  name: string;
  club: { slug: string; name: string };
  age: number | null;
  /** League minutes this season. */
  minutes: number;
  score: number;
  /** Gap to the candidate above, or the tie-break that placed them. */
  ranking_note: string | null;
  components: Record<"position_fit" | "performance" | "style" | "age_fit" | "value_gap", TargetComponent> & {
    /** Only when the API's tactical-fit flag is on (and never in older shortlist snapshots). */
    tactical_fit?: TargetComponent;
  };
};

export type ClubTargets = {
  club: { slug: string; name: string };
  slot: Need["slot"];
  label: string;
  as_of: string;
  season: string;
  config_version: string;
  weights: Record<string, number>;
  need: { rank: number; score: number; severity: Need["severity"] };
  inputs: Record<string, unknown>;
  incumbent_level: number | null;
  successful_players: { basis: "slot" | "group" | "none"; players: Record<string, unknown>[] };
  /** Players at the slot not ranked, by reason. */
  excluded: Record<string, number>;
  candidates_total: number;
  /** Best first. */
  candidates: Target[];
  // Display only: archetypes score only through tactical_fit, when the API's flag is on.
  // Absent from responses cached before the API added it; read as "no active fit".
  archetypes?: {
    fit_id: number | null; // null: no active fit
    players: Record<string, PlayerArchetype>; // player id -> archetype
    missing: Record<string, ArchetypeMissing>; // candidates without one, and why
  };
};

/** GET /operator/status (operators only): how current the stored data is. */
export type OperatorStatus = {
  current_season: string | null;
  snapshots: {
    source: string;
    dataset: string;
    version: string;
    data_through: string | null;
    retrieved_at: string;
  }[];
  valuation_models: { version: string; variant: string; trained_at: string }[];
  style_build: { id: number; built_at: string; window_seasons: string[] } | null;
};

/**
 * A frozen copy of how the target-ranking engine placed a player for one
 * squad need, taken when the player was added to a shortlist. Every value is
 * copied from GET /clubs/{slug}/needs/{slot}/targets unchanged; `config_version`
 * and `as_of` identify the engine run. `v` versions this shape.
 */
export type ShortlistSnapshot = {
  v: 1;
  as_of: string;
  season: string;
  config_version: string;
  club: { slug: string; name: string };
  slot: Need["slot"];
  label: string;
  need: ClubTargets["need"];
  /** The player as the ranking listed them. */
  player: Pick<Target, "player_id" | "name" | "club" | "age" | "minutes">;
  rank: number;
  candidates_total: number;
  score: number;
  ranking_note: string | null;
  weights: Record<string, number>;
  components: Target["components"];
};

/** One number in a scouting report and the fact it came from (app/reports/schemas.py). */
export type ReportClaim = { field: string; text: string; value: number; quote: string };

export type ReportDraft = {
  headline: string;
  summary: string;
  strengths: string[];
  concerns: string[];
  claims: ReportClaim[];
};

/** Exactly what Claude saw (app/reports/facts.py): values by field id, and each number's unit. */
export type ReportFacts = {
  v: number;
  season: string;
  config_version: string;
  style_build_id: number | null;
  valuation_model_version: string | null;
  values: Record<string, string | number | boolean | null>;
  units: Record<string, { unit: string; places: number }>;
};

/** POST /reports and GET /reports/lookup. Only "ready" carries a report, and only a validated one. */
export type ReportStatus = "ready" | "generating" | "retrying" | "unavailable" | "none";

export type ScoutingReport = {
  /** generating/retrying/unavailable/none come from the stored attempts; never with a report. */
  status: ReportStatus;
  validated: boolean;
  reason: string | null;
  attempt_number: number | null;
  attempted_at: string | null;
  cached: boolean;
  report: ReportDraft | null;
  facts: ReportFacts | null;
  facts_hash: string | null;
  attempt_id: number | null;
  model_requested: string | null;
  model_served: string | null;
  prompt_version: string | null;
  schema_version: number | null;
  config_version: string | null;
  as_of: string | null;
  generated_at: string | null;
};

/** Who and what a stored report or generation is about. Mirrors reports.schemas.Subject. */
export type ReportSubjectInfo = {
  player_id: number;
  player_name: string;
  club_slug: string;
  club_name: string;
  slot: string;
  need_label: string;
};

/** One of the signed-in scout's own validated reports (GET /reports/{id}). */
export type StoredReport = ScoutingReport & { report_id: number; subject: ReportSubjectInfo };

/** One generation the signed-in scout started; never carries draft text. */
export type ReportHistoryItem = {
  generation_id: string;
  subject: ReportSubjectInfo;
  started_at: string;
  finished_at: string;
  attempts: number;
  validation_status: string;
  report_id: number | null;
  as_of: string;
};

export type ReportHistory = { items: ReportHistoryItem[]; total: number; limit: number };

/** The newest checked report the signed-in scout generated for one player and need. */
export type SavedReport = {
  report_id: number;
  subject: ReportSubjectInfo;
  as_of: string;
  generated_at: string;
};

// ---------- Operator: identity review queue (mirrors app/schemas.py) ----------

/** A possible counterpart the matcher considered, as it stored it. */
export type UnmatchedCandidate = {
  key: string;
  player_id: number | null;
  name: string | null;
  birth_date: string | null;
  club: string | null;
  score: number | null;
  stage: string | null;
  failed_on: string | null;
  claimed_by: string[] | null;
};

export type MatchDecision = {
  id: number;
  source: string;
  decision: "link" | "reject" | "no_match";
  external_id: string | null;
  player_id: number | null;
  player_name: string | null;
  reason: string;
  /** "operator:<user id>" from the console, a name from the CLI. */
  decided_by: string;
  decided_at: string;
  active: boolean;
  /** A withdrawal note from `resolve undo`: records who withdrew `withdraws` and why. */
  withdrawal: boolean;
  withdraws: number | null;
};

export type UnmatchedRecord = {
  id: number;
  source: string;
  dataset: string;
  side: "source_record" | "our_player";
  external_id: string | null;
  player_id: number | null;
  name: string;
  birth_date: string | null;
  club_name: string | null;
  reason: string;
  candidates: UnmatchedCandidate[];
  first_seen_at: string | null;
  last_seen_at: string | null;
  decisions: MatchDecision[];
};

export type UnmatchedQueue = {
  sources: { source: string; open: number }[];
  source: string | null;
  items: UnmatchedRecord[];
  total: number;
  limit: number;
};

// ---------- Operator: playstyle archetypes (app/schemas.py ArchetypesOut) ----------

export type ArchetypeName = {
  name: string;
  reason: string;
  decided_by: string;
  decided_at: string;
};

export type ArchetypeMetric = { metric: string; z: number; per90: number };

export type Archetype = {
  lineage_id: number;
  position: "DEF" | "MID" | "FWD";
  ordinal: number;
  name: string;
  default_name: string;
  size: number;
  in_use: boolean;
  centroid_z: Record<string, number>;
  centroid_per90: Record<string, number>;
  distinctive: ArchetypeMetric[];
  names: ArchetypeName[];
};

export type ArchetypeGroupMetrics = {
  n: number;
  k: number;
  sizes: number[];
  min_size: number;
  silhouette: number;
  shuffled_silhouette: number;
  ari: number | null;
  role_lift: number | null;
  passed: boolean;
};

export type ArchetypeFit = {
  id: number;
  fitted_at: string;
  vector_version_id: number;
  passed: boolean;
  is_active: boolean;
  metrics: Record<string, ArchetypeGroupMetrics>;
};

export type Archetypes = { fit: ArchetypeFit | null; archetypes: Archetype[] };
