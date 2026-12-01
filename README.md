# EPL AI Scout

A Premier League scouting platform.

## Structure

```
apps/
  web/   Next.js (TypeScript, App Router, Tailwind CSS): interface, auth, shortlists
  api/   FastAPI (Python 3.12, uv): football data, models, engines
docker-compose.yml   Postgres 17 + pgvector for apps/api
```

## Getting started

Prerequisites: Node.js 20.19+ (24 LTS recommended, see `.nvmrc`), npm, Python 3.12, [uv](https://docs.astral.sh/uv/), Docker.

```bash
npm install              # web dependencies (npm workspaces)
(cd apps/api && uv sync) # api dependencies

# create apps/api/.env with DATABASE_URL first (see Environment variables)
npm run db:up            # Postgres + pgvector on localhost:5433
npm run api:migrate      # create the football tables
npm run api:ingest       # load the current season from Fantasy Premier League (~20 s)
npm run api:ingest:history  # optional: load the 3 previous seasons' totals (after api:ingest)
npm run api:ingest:transfermarkt  # optional: Transfermarkt market values and contracts (after api:ingest)
npm run api:ingest:transfermarkt-api  # optional, scheduled: current values from the local Transfermarkt API

npm run dev:api          # http://localhost:8000 (docs at /docs)
npm run dev:web          # http://localhost:3000
```

Run `npm run api:ingest` again to refresh the data. Responses are cached per day under `apps/api/data/raw/fpl/`; add `-- --refresh` to fetch again on the same day.

## Scripts

Run from the repo root.

| Script | Runs | What it does |
|---|---|---|
| `dev:web` | `next dev` in `apps/web` | Starts the web app with hot reload on port 3000. |
| `build:web` | `next build` in `apps/web` | Production build. Doesn't need the API running. |
| `lint:web` | `eslint` in `apps/web` | Lints the web app. |
| `dev:api` | `uv run uvicorn app.main:app --reload` | Starts the API with auto-reload on port 8000. |
| `db:up` | `docker compose up -d --wait db` | Starts Postgres 17 with pgvector in Docker on port 5433, and waits until it accepts connections. Data persists in a Docker volume. The first start also creates the empty `epl_scout_test` database for tests. |
| `db:down` | `docker compose stop db` | Stops the database container and keeps its data. |
| `api:migrate` | `uv run alembic upgrade head` | Applies any database migrations not yet run (it creates the tables on first run). Safe to repeat. |
| `api:ingest` | `uv run python -m app.ingest.fpl`, then `app.similarity.build` | Downloads the current season from Fantasy Premier League and reloads the season's clubs, players and stats in one transaction. It rolls back unless every player's stored rows match FPL's season totals. It then rebuilds the style vectors, which writes nothing if the data hasn't changed. |
| `api:ingest:history` | `uv run python -m app.ingest.fpl_history` | Loads season totals for the 3 seasons before the current one from FPL's per-player history into `player_season_totals`. Run it after `api:ingest`. It reads every player's history once per day (cached) and reports rows it couldn't link, couldn't read, or left out. Add `-- --seasons N` for a different number of seasons. |
| `api:ingest:transfermarkt` | `uv run python -m app.ingest.transfermarkt` | Downloads the dcaribou/transfermarkt-datasets snapshot (CC0-1.0, used with Transfermarkt's written permission) into `apps/api/data/raw/transfermarkt/<build date>/`, links its players to ours, and loads their market-value history and contract expiry. Re-running the same snapshot writes nothing. Run it after `api:ingest`. The dataset stopped updating in July 2026: values end 12 June 2026. Add `-- --refresh` to download again. |
| `api:ingest:transfermarkt-api` | `uv run python -m app.ingest.transfermarkt_api` | Scheduled job: loads current 2026/27 Premier League market values from the self-hosted [transfermarkt-api](https://github.com/felipeall/transfermarkt-api) at `TRANSFERMARKT_API_URL` (default `http://127.0.0.1:8100`; local hosts only). It makes one request every 5 seconds, caches every response under `apps/api/data/raw/transfermarkt-api/<date>/`, and fetches a player's value history only when their value has changed. Re-running on the same day reuses the cache and writes nothing. Flags: `-- --refresh`, `-- --all-histories`, `-- --delay N` (minimum 2). Never run it from a web request. |
| `api:ingest:transfermarkt-profiles` | `uv run python -m app.ingest.transfermarkt_profiles` | Scheduled monthly job: fetches each linked player's profile from the local Transfermarkt API (same throttle and cache as `api:ingest:transfermarkt-api`) and stores their contract expiry with the date it was signed (`signed_on`, the later of joining and the last renewal). About an hour at one request every 5 seconds; a re-run the same day resumes from the cache. Each run also adds a dated copy of every contract to the contract history, which the valuation features read. Add `-- --from-cache YYYY-MM-DD` to reload a cached day with no requests. |
| `api:valuation:features` | `uv run python -m app.valuation.features` | Builds the valuation feature table (one row per player per season, only data from before each 30 June snapshot) and prints row counts and the share of missing values per feature. Needs `api:ingest:history -- --seasons 5`. |
| `api:valuation:train` | `uv run python -m app.valuation.train` | Trains the two valuation models (with and without the previous value) on a season-based split, compares them with the baselines on the test season, stores each model with its metrics, and writes the bargain signal for current players. A model is activated only if it beats its baseline. |
| `api:valuation:predict` | `uv run python -m app.valuation.predict` | Re-scores current players with the active models (for example after new market values arrive). Writes only the rows that changed. |
| `api:similarity:build` | `uv run python -m app.similarity.build` | Rebuilds the style vectors (xG, xA, tackles, CBI and recoveries per 90 over last season plus this season, normalised within position) for players with 900+ minutes. Runs automatically after `api:ingest`, and writes nothing when the inputs haven't changed. |
| `api:similarity:evaluate` | `uv run python -m app.similarity.evaluate` | Checks that neighbours make football sense: how often they share the player's Transfermarkt role compared with random players, and how stable vectors are across seasons. Read-only. |
| `api:identity:report` | `uv run python -m app.identity.report` | Match rate per source from the latest matcher runs: links by method, unmatched records by reason, fuzzy-link scores and the change since the previous run. |
| `api:identity:resolve` | `uv run python -m app.identity.resolve` | Operator decisions on player links: `open --source transfermarkt` lists unmatched records with candidates; `link`, `reject` and `no-match` (with `--reason` and `--by`) record a decision that later runs never overwrite; `undo --decision N` withdraws one. |
| `api:test` | `uv run pytest` | Runs the API tests against `epl_scout_test`, never the main database. |
| `api:lint` | `ruff check` and `ruff format --check` | Lints and checks formatting of the API code. |

## Checks

```bash
npm run api:test    # pytest, against the epl_scout_test database
npm run api:lint    # ruff
npm run lint:web
npm run build:web   # doesn't need the API running
```

## Environment variables

The API reads its settings from environment variables, then `apps/api/.env`. Create that file before the first run:

```bash
printf 'DATABASE_URL=postgresql+psycopg://scout:scout@localhost:5433/epl_scout\n' > apps/api/.env
```

| App | Variable | Default |
|---|---|---|
| api | `DATABASE_URL` | required. The value above matches `docker-compose.yml`; keep the `postgresql+psycopg://` driver prefix. |
| api | `TEST_DATABASE_URL` | the `DATABASE_URL` server, with `_test` added to the database name |
| web | `API_URL` | `http://localhost:8000` |

Keep secrets in `.env` files. Every `.env*` file is gitignored.
