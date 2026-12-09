# apps/api: data pipeline conventions

## Sources (approved; check terms before adding another)

- **FPL** (bootstrap-static, element-summary, fixtures): the roster, season stats, advanced stats (xG, xA, defensive counts) and past seasons. Used with the Premier League's written permission (confirmed 2026-11-17); FPL's own T&Cs (clause 28) otherwise forbid automated extraction. Add any conditions of that permission here as rules.
- **Transfermarkt**, used with Transfermarkt's written permission (confirmed 2026-11-17); its terms otherwise forbid scraping and AI use:
  - **Bulk:** dcaribou/transfermarkt-datasets (CC0-1.0), `app.ingest.transfermarkt`. Frozen: values end 2026-06-12, and contracts and clubs are a July 2026 snapshot.
  - **Live:** the self-hosted felipeall/transfermarkt-api, `app.ingest.transfermarkt_api`.
    - Local hosts only (`TRANSFERMARKT_API_URL`, default `http://127.0.0.1:8100`).
    - Runs as a scheduled job only: never import it from a router or call the API from a web request (`test_no_web_route_imports_the_job` checks).
    - **Profiles** (`app.ingest.transfermarkt_profiles`, monthly): contract expiry plus `joined_on`, `renewed_on` and `signed_on` (the later of the two) for every linked player. The frozen bulk load never overwrites these contracts.
    - Each run also appends a dated copy of every contract to `player_contract_snapshots` (`captured_on` = fetch day, never overwritten). Run it every month: history can't be filled in after the fact. `--from-cache DAY` reloads a cached day with no requests.
- **Sending to Claude:** both written permissions cover sending FPL- and Transfermarkt-derived fields to the Claude API for scouting reports (confirmed 2026-12-07).
- Market values are EUR as published, never converted or estimated. Show a value's date wherever it's shown.
- **Not available from any allowed source:** progressive passes and carries, pressures, duels, aerials, shot-stopping quality (post-shot xG). Don't add a source for them without checking its terms.

## Fetching and raw cache

- Every response is saved untouched under `data/raw/<source>/<date>/` before parsing (via a `.part` file, never half-written). A re-run the same day reuses the cache.
- **Throttling:**
  - FPL: at most 5 requests at a time.
  - Transfermarkt live: one request at a time, at least 5 s apart (2 s floor). It backs off on 429/5xx and stops the run if the upstream stays blocked, loading nothing.
- **Versions:** each bulk download or live run is a `source_snapshots` row (file SHA-256s, `data_through`). Every value and contract row cites its snapshot.
- Tests use fixtures or a mock transport, never a live source.

## Storing

- Every schema change is a reviewed Alembic migration, and `uv run alembic check` must report no drift.
- **Seasons** are keyed by label (`"2026-27"`), and exactly one is current. There's one stats row per (player, season, club), so a mid-season transfer gives two rows.
- **Past seasons** live in `player_season_totals` (`app.ingest.fpl_history`): no dates, never current, and no club split. FPL's history covers only players still in the game.
- **Totals, not rates.** Per-90 values and percentiles are computed on read.
  - Exception: a source's snapshot figure that can't be rebuilt from totals (FPL `form`). Store it as given, on the current-club row, with `ingested_at`.
- A field the source didn't track that season is null, never 0.
- **External ids** are `(source, external_id)` rows, and only ids stable across seasons (FPL `code`, never its per-season `id`). A new source adds rows, not columns.

## Idempotent upserts

- Upserts use `on_conflict_do_update` with a `WHERE` clause on `is_distinct_from`, so a row is rewritten only when a data value changes.
  - Provenance (`snapshot_id`, `ingested_at`) moves only with a real change.
  - Count written rows with `RETURNING`, never `rowcount`.
  - Batch at most 5,000 rows per insert (Postgres has a 65,535-parameter limit).
- Re-running a job on the same input writes nothing. Check this with a test.
- The FPL ingest rolls back unless every player's rows match FPL's season totals.
- The frozen bulk load never overwrites a value the live API wrote for the same date, because Transfermarkt revises values.
- Never drop a record silently: count every skip by reason and log examples.

## Player identity (`app/identity/`)

- Players are created only from FPL, by `code`. Every other source links to them through one deterministic matcher, never ML. The first decisive stage wins:
  1. **Manual decisions**;
  2. **stored links**, kept and never changed automatically; contradicting evidence is queued as `conflict_with_existing_link`;
  3. **rules**, with the same birth date unless stated:
     - R1: same words in any order;
     - R2: one name's words within the other's, with given names agreeing;
     - R3: the reviewed alias table;
     - R4: no birth date on one side, but the same club this season (any of the player's clubs);
  4. **fuzzy:** word-aligned score ≥ 0.75, at least 2 words on each side, and 0.10 ahead of the next candidate.
- **Where results go:**
  - `player_source_ids.method` records how each link was made;
  - records that couldn't be matched go to `unmatched_records`, with candidates and a reason;
  - each run is a `match_runs` row with its settings and counts.
- The threshold was measured on real pairs: twins born the same day must stay below it. Re-measure before changing it (`tests/test_identity_stages.py`).
- Add to `aliases.py` only from a real pair you've checked.
- Match rate: `npm run api:identity:report`.

## Manual overrides always win

- Decisions live in `player_match_decisions` (`link`, `reject`, `no_match`) and are made with `npm run api:identity:resolve -- ...`.
  - They're append-only: a new decision supersedes the old one, which is kept, never deleted.
  - Every decision needs a reason.
- The matcher applies decisions first and only reads them, so no run ever overwrites a manual decision or changes a `manual` link.
- **Operator console** (`app/identity/review.py`, `app/routers/operator_identity.py`, operator role only): the same decisions, made through `resolve.decide`.
  - Confirm match → `link`; reject all candidates → one `reject` per candidate; out of scope → `no_match` on the record's external id or player id.
  - The request carries only the record id, a candidate key (which must be one of that record's stored candidates) and a reason. A record no longer open → 409.
  - `decided_by` is `operator:<user id>`; apps/web turns it into the account name.
  - Withdrawals (`undo`) are notes superseded by themselves, so the API flags them as `withdrawal`.
- Removing or moving a link deletes the data loaded through it. A new manual link gets its data on the source's next run.

## Valuation features (`app/valuation/features.py`)

- One row per player per feature season (from 2022-23, ≥ 270 minutes). Snapshot D = 30 June after the season. The target is the latest value in (D − 60 days, D].
- Every query is bounded by D. Previous value: the latest on or before D of the season before. Contract: the latest `player_contract_snapshots` capture on or before D. Never read `player_contracts` (the current contract) in features: whether it was signed before D depends on renewals and transfers after D, so even its missing values leak. History starts 2026-11-30, so contract features are missing for every season until a snapshot date passes with captures before it (2027-06-30 is the first).
- Only birth date and position are static, and they're listed in `STATIC` with the reason. `test_valuation_features.py` fails if anything else uses data after D, including whether a value is missing. Keep that test passing for every new feature.
- Needs `npm run api:ingest:history -- --seasons 5`, because 2021-22 supplies 2022-23's `minutes_prev`.

## Valuation models (`app/valuation/train.py`, `predict.py`)

- Split by season: the last completed feature season is test, the one before it validates, and the rest train. The test season is scored once, by the model refit on train + validate.
- Tuning is the fixed 12-point grid in `GRID` only. Don't add tuning to get past a baseline; a model that fails is stored and reported as failing.
- Bars: `no_prev` must beat B1 (age band × position median) and `with_prev` must beat B2 (last value carried forward), on test log-RMSE *and* MdAPE. A shuffled-target model must not beat B1 on validate. Only a passing model can be `is_active` (a check constraint enforces this).
- `valuation_models` stores the artifact (XGBoost JSON), features, seasons, grid, metrics and a data fingerprint. Retraining on the same rows finds the same row.
- `valuation_predictions` covers the test season, plus the bargain signal (predicted minus latest value, with that value's date) for current players. Read only predictions from active models.

## Style similarity (`app/similarity/`)

- **Vector:** xG, xA, tackles, CBI and recoveries per 90, in that order, over the previous complete season plus the current season to date (totals summed, then divided).
  - Goals, assists and team metrics (xG conceded, clean sheets) are left out.
  - Forwards' CBI has weight 0.
  - Weights are fixed in `vectors.py`, never tuned.
- **Normalisation:** z-scores within the FPL position group, against the players given a vector in the same build (population sd), clipped to ±3. Compare players only within a group.
- **Who gets a vector:** players with ≥ 900 window minutes. A null count is skipped with a reason, never 0. Goalkeepers get none: every allowed keeper metric describes the defence, and shot-stopping data isn't available.
- **Builds:** each build is an immutable `style_vector_versions` row, fingerprinted. An unchanged rebuild writes nothing; a changed one becomes current in the same transaction. `npm run api:ingest` chains the build.
- **Search:** exact Euclidean search (`<->`) with a btree index on (version, position). No ANN index below about 10k vectors per build: HNSW is approximate and loses recall under filters.
- **Checks:** run `npm run api:similarity:evaluate` after changing anything above. DEF and MID need a role-agreement lift of at least 1.5.

## Playstyle archetypes (`app/similarity/archetypes*.py`, `archetype_store.py`)

- **Fit rarely, assign every time.** A fit is an explicit operator step (`npm run api:archetypes:fit`), never part of `api:ingest`. It runs Ward clustering per FPL group (DEF, MID, FWD; no goalkeepers) on the current build's stored embeddings, input sorted by player id, so it's deterministic. A player's archetype is the nearest stored centroid at read time (ties go to the lower ordinal); assignments have no table.
- **K is fixed per group** in `archetypes.K`, chosen once from `npm run api:archetypes:explore` (the smallest k within 0.02 of the best silhouette, every cluster ≥ 10). Re-run explore before changing it.
- **Checks per group:** silhouette ≥ 0.20, at least 0.05 above the same k on shuffled features, cross-season ARI ≥ 0.30, every cluster ≥ 10 players. A failed group is stored with `in_use = false` and its candidates score neutral (`no_archetypes`). Transfermarkt role lift is reported, not a bar.
- **Versions:** each fit is a fingerprinted `style_archetype_fits` row; an unchanged refit writes nothing. Only a passing fit can be active (a database check), and only `npm run api:archetypes:activate -- FIT_ID` activates one. Activating changes rankings when the flag is on, so ask first.
- **Stable labels:** a refit matches each new centroid to the previous fit's in the same group (Hungarian, within 1.0 z) and inherits its `lineage_id`; unmatched clusters start a new lineage, and old ones are never reused.
- **Names:** `default_name` comes from the centroid's most distinctive z-scores through the phrase table (weight-0 metrics skipped). Operators rename a lineage in `/operator/archetypes` (append-only `style_archetype_names`, the newest wins, reason required). A name is display only: it never changes a score or `CONFIG_VERSION`.

## Engines (`app/engines/`)

**Rules (approved):**
- **Deterministic rules only.** No ML, no LLM, no randomness, no hidden scoring. Every component is a documented formula in `components.py`, scaled 0–1, and ties always break by a fixed order.
- **Every output shows its working.** Each score carries its component scores, the weight applied to each, and the raw inputs it came from, so a total can be recomputed by hand from the response.
- **Weights change only in `config.py`.** That's where every weight and threshold lives. Change them there, never in engine code, and re-derive the fixture tests. `CONFIG_VERSION` (a hash of the config) is stamped on every response, so a change is visible.

**Details:**
- **Slots:** 10 slots from Transfermarkt positions (`player_positions`, filled by the profiles job), mapped in `config.POSITION_SLOT`. Players without a profile are counted as `unslotted`, never guessed.
- **Purity:** the engines are pure functions of an `inputs.League` and never write to the database.
- **Squad needs** (`needs.py`, `GET /clubs/{slug}/needs`):
  - five components (depth, age, concentration, contract, incumbent_quality), each 0–1, each with its raw numbers and a finding;
  - score = weighted mean, then a severity band;
  - ties break by score, then slot order.
- **Goalkeepers:** depth counts every keeper in the squad (backups rarely play), minutes concentration isn't scored (score null, weight 0; the need is the weighted mean of the rest), and age risk starts at 34, not 31. All three are set in `config.py` (`DEPTH_COUNTS_UNUSED`, `CONCENTRATION_NOT_SCORED`, `OLD_AGE_BY_SLOT`).
- **Target ranking** (`targets.py`, `GET /clubs/{slug}/needs/{slot}/targets`):
  - five components (position_fit, performance, style, age_fit, value_gap), weighted by `TARGET_WEIGHTS`;
  - ties break by score, then performance, then minutes (all descending), then player id;
  - the club's own players are never candidates; they're counted under `excluded`;
  - each component also has a `contribution` (the contributions add up to the score) and a `reason`. Each candidate has a `ranking_note` with the gap to the one above, or the tie-break that placed them. Reasons are built only from the raw numbers, in `reasons.py`;
  - style compares a candidate with the players the club "succeeds with", using the same similarity score as `GET /players/{id}/similar` (`app.similarity.vectors.similarity`). "Succeeds with" means a club player with a style vector who scores at least the 60th percentile on their own main position's metrics, with at least half the club's match minutes. Players in the need's slot are used first, then its FPL group.
- **Tactical fit (flagged, off by default):** with `config.TACTICAL_FIT_ENABLED`, target ranking adds a sixth component, `tactical_fit` = the club's successful minutes in the candidate's archetype / its successful minutes with any archetype in the candidate's group, and uses `TACTICAL_FIT_WEIGHTS` (style .10, tactical_fit .10). With the flag off, no component, input or key is added and `CONFIG_VERSION` ignores the flagged settings, so rankings are byte-identical (`tests/test_engine_tactical_fit.py` checks them against `tests/golden/targets_flag_off.json`). Clustering lives in `app/similarity/`, outside the engine; the engine only reads stored centroids, so the no-ML rule still holds.
- **Missing data** scores `NEUTRAL` (0.5) with a `missing` reason. It's never dropped and never scored 0.
- **Tests:** `tests/test_engine_needs.py` and `tests/test_engine_targets.py` hold a six-club fixture league whose answers are derived by hand in their docstrings. Re-derive them before changing a formula or weight.

## Auth (`app/auth.py`)

- **Every protected route** depends on `CurrentUser` (any signed-in user) or `Operator` (operator role), directly or through its router's `dependencies`. Public football routes stay public. `tests/test_auth.py` fails if a route under `/me`, `/operator`, `/shortlists` or `/reports` lacks the bearer check.
- **The token:** apps/web mints it (Better Auth `jwt` plugin). EdDSA only, `kid` required, public keys from `AUTH_JWKS_URL` (cached 5 minutes, refetched for an unknown `kid`). `iss`, `aud`, `exp`, `iat` and `sub` are required, `role` must be `scout` or `operator`, and leeway is 30 s.
- **Answers:** no, unsigned, tampered, expired or foreign token → 401; a scout on an operator route → 403; JWKS unreachable → 503.
- FastAPI never holds `BETTER_AUTH_SECRET` or any signing key. Tests sign with a local Ed25519 key and override `get_key_resolver`.
- **Migrations:** Alembic ignores every schema but `public` (`include_name` in `migrations/env.py`), so it never touches apps/web's `auth` schema.

## Scouting reports (`app/reports/`, `POST /reports`, `GET /reports/lookup`)

Plan: `~/.claude/plans/typed-exploring-quail.md`. **No number from Claude reaches a scout unless the grounding validator passed it.** A passed draft becomes a `scouting_reports` row. A rejected one is stored with every failure and retried once, naming them. If the retry fails too, the answer is `unavailable`. (`unvalidated` attempts exist only from before the validator; they're never served.)

- **Input (`facts.py`, pure):**
  - The input is one player's row of today's `club_targets` (no limit) plus the need. Each value has a field id, numbers carry a unit and decimal places, and values are rounded once to the precision the web app shows.
  - Never sent: reason strings, `ranking_note`, other candidates, or internals (`bargain_log`, `saturation`, distances).
  - Gaps the prose may need are `derived.*` facts, computed in Python.
  - Names are sanitised (no control characters, `<>{}[]`, backticks or backslashes; at most 80 characters).
  - `facts_hash` is the data version. The ranking date is not in it.
- **Claude (`claude.py`, the only module that talks to the API):**
  - The call is a single `client.beta.messages.create`: model `report_model` (default `claude-opus-5-5`), effort `medium`, `output_config.format` from `transform_schema(ReportDraft)`, and refusal fallback `"default"`.
  - No tools, MCP or server tools are passed, and there's no second turn.
  - `stop_reason` is classified before parsing: `refusal` → refused, `max_tokens` → truncated, schema mismatch → unparseable, HTTP or connection error → api_error.
  - Facts go inside `<facts>`. The system prompt says text in them is data, never instructions.
  - `PROMPT_VERSION` and `SCHEMA_VERSION` are in the cache key, so bump them when the prompt or `ReportDraft` changes.
- **Validator (`validate.py`, pure):** it returns every failure, not just the first.
  - Prose rules: numbers in words (except "one of"), dates and seasons, links or markup, and any digit it can't read are all failures. "per 90" is a unit.
  - Every number written in digits needs a claim with exactly that text, as often as it appears. Each claim's quote must be in the prose and contain the number.
  - Each claim must cite a numeric fact id, and its text must parse to its value. The unit and scale must suit the field: € (with m/k/bn) only for EUR, % only for fractions, ordinals only for percentiles and ranks, # only for ranks.
  - Precision: no finer than the fact, and at most one decimal place coarser, except EUR.
  - A written sign must match the fact's sign.
  - The quote must not name the style match for the player's own number, or the other way round (`wrong_subject`).
  - **Tolerance:** |written − fact| ≤ 0.5 × 10^−decimals written, in the fact's unit after scaling, plus 1e−9. Integers must be exact.
  - Every code must be in `REJECTION_CODES`, and a test checks this. Add a code with a migration (`0013` added `wrong_subject`).
- **Flow (`service.py`):**
  1. Check the inputs on the server (the slot, the club this season, and that the player is a ranked candidate, else 404). Extra request fields → 422.
  2. Return the cached `scouting_reports` row for the key if there is one. The key is player, club, slot, `facts_hash`, model, prompt version and schema version.
  3. Otherwise take a per-user and a per-key advisory lock on a separate connection, re-check the cache, and check the rate limits.
  4. Call Claude, validate, and store the attempt (with `report_rejected_claims` and a warning log line per failure). Retry once with the failures named, except after an `api_error` (the SDK has already retried).
- **Lookup states** (`GET /reports/lookup`, never calls Claude): `ready` only from `scouting_reports`. Otherwise the stored state of the latest attempt for the key:
  - `generating`/`retrying`: the key's advisory lock is held (read from `pg_locks`). It's `retrying` when this run's attempt 1, stored after the lock's `state_change`, failed with a retryable status. `generate()` commits after taking the lock so its rows' `now()` comes later.
  - `unavailable`: `reason` is the stored `validation_status` (`api_error` → `busy`; `unvalidated` is never served).
  - No draft is returned in any of them. apps/web polls it through `/api/reports/status`.
- **Limits:** counted from `report_attempts` by distinct `generation_id`: `REPORT_LIMIT_PER_HOUR` (10) and `REPORT_LIMIT_PER_DAY` (30) per user, and `REPORT_LIMIT_GLOBAL_PER_DAY` (300) in total. Over a limit → 429 with `Retry-After`. Cache hits are free.
- **Key:**
  - `ANTHROPIC_API_KEY` is a `SecretStr` in `apps/api/.env`, which the user edits.
  - When it's unset, the endpoint answers `unavailable` / `not_configured` and makes no call.
  - It never reaches apps/web: `test_apps_web_never_mentions_the_anthropic_key` checks.
- **Tables:**
  - **`report_attempts`:** one row per call, with `user_sub`, `user_role`, `validation_status`, `model_requested`/`model_served`, prompt and schema versions, the draft and token counts.
  - **`report_rejected_claims`:** for the validator.
  - **`scouting_reports`:** validated reports only. A composite FK on `(attempt_id, 'passed')` enforces it.
  - **JSONB that may be empty** uses `JSONB(none_as_null=True)`; otherwise Python `None` is stored as JSON `null` and slips past `IS NOT NULL` checks.
- **Tests:** `test_report_validate.py` (deliberately wrong reports), `test_report_facts.py`, `test_report_writer.py` (a fake SDK client, no network) and `test_reports_api.py` (a fake writer via `get_report_writer`, including the concurrency test).

## Gotchas

- Settings come from `app/config.py` (pydantic-settings), which loads `apps/api/.env`. Claude can't read or write `.env` files (a deny rule), so never open them.
  - Check the connection with `make_url(...).render_as_string(hide_password=True)`.
  - Ask the user to edit `.env`.
- `position` is a reserved word in Postgres type names, so the enum type is `player_position`.
- Tests run against the `epl_scout_test` database, with the schema built by the real migrations (`npm run api:test`).
