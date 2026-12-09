# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

EPL AI Scout is a Premier League scouting platform: `apps/web` (Next.js) and `apps/api` (FastAPI).

## Project rules

- **Deterministic Python makes every scouting judgement**: squad needs, rankings and scores. The LLM only explains decisions that have already been made; it never produces or changes them.
- **Every number shown to a user must be traceable to a database row.**
- **Ownership:** `apps/web` owns the interface, auth and shortlists. `apps/api` owns football data, models and engines.

## Design system (apps/web)

- Tokens live in `apps/web/styles/tokens.css` and component classes in `apps/web/styles/components.css`. Use the token utilities (`bg-surface`, `text-fg-muted`, `border-border`, `pos-*`, `pct-*`) instead of raw Tailwind palette colours.
- No club crests, league logos or player photos anywhere.
- Format every stat through `lib/format.ts`. Values the data source doesn't provide show "Not yet available" (`components/ui/not-available.tsx`), never an estimate. An en dash means not applicable (e.g. per-90 under 270 minutes), never `0`. Numeric columns are right-aligned with tabular figures (`.num`).
- Colour is never the only signal: percentile colours sit next to the number, and position colours next to the GK/DEF/MID/FWD label.
- Form errors use the `--danger` token through `.field-error` (under a field, linked with `aria-describedby`) and `.form-alert` (above the form, `role="alert"`), always as text. Never use it for data; low percentiles keep `--pct-1`.
- Radars: fixed scales per position group, and always show minutes played and the comparison pool.
- Every chart gets a short plain-language explanation beside it (`.chart-block` + `.chart-note`).
- Sortable tables use `components/ui/sort-header.tsx` with `lib/sort.ts`; missing values always sort last. On phones, also offer the sort as a menu, since headers scroll out of view.
- Long tables add `.table-scroll--sticky-header` so column labels stay on screen while scrolling: from 1024px they stick under the site header, and below that the table scrolls inside a viewport-height box.
- Percentiles compare a player only with the same position (at least 270 minutes), and always state the pool size and the player's minutes.
- Reserve space for unbuilt features with `components/ui/empty-slot.tsx` (dashed panel, "Not built yet", never any numbers).
- Per-90 values and percentiles come from the API (null, shown as `–`, under 270 minutes). The web app formats them; it never computes them.

## Data (apps/api)

- Pipeline conventions (approved sources and their permissions, raw caching, idempotent upserts, player identity, manual overrides) are in `apps/api/CLAUDE.md`.
- **Table ownership:** football tables belong to apps/api (SQLAlchemy 2, Alembic) in the `public` schema. App tables belong to apps/web, managed with Drizzle: auth in the `auth` schema, product data (shortlists) in `app`. Neither side migrates the other's tables, and there are no cross-app foreign keys.
- **Seasons:** the API defaults to the current season when no `season` is given. Rankings (e.g. `GET /in-form`) are ordered in the API, never in the web app.
- apps/web reads data only through `lib/api.ts`, inside `<Suspense>` after `await connection()`, so `next build` never needs the API. Keep `lib/types.ts` in step with `app/schemas.py`.

## Auth

- **apps/web (Better Auth, `lib/auth.ts`):** email + password only, database sessions (7 days, sliding daily, no cookie cache), roles `scout` (every sign-up) and `operator`. Change a role only with `npm run web:user:role -- <email> <scout|operator>`, which also signs that user out.
- **Schema split:** Drizzle owns `auth` only (`schemaFilter`, journal in `auth`); Alembic owns `public` only (`include_name` in `migrations/env.py`). apps/web connects as `scout_web`, which can't read `public` (`apps/api/docker/initdb/02-auth-schema.sql`). Apply reviewed SQL with `npm run web:db:migrate`, never `push`.
- **Server checks are the security:** every protected page and server action calls `requireUser()` or `requireOperator()` from `lib/session.ts` (operator areas 404 for scouts). `proxy.ts` only bounces visitors with no cookie, and the header menu is display only.
- **Operator console (`app/operator/`):**
  - `layout.tsx` draws the frame and checks the role only so scouts never see it. Layouts don't re-render on navigation, so every `page.tsx` and every exported action in a `"use server"` file there calls `await requireOperator(...)` first.
  - Sections live in `lib/operator-sections.ts`.
  - Tests enforce it in both apps: `tests/operator-guards.test.ts` in the web app, and in FastAPI `test_every_operator_route_requires_the_operator_role` and `test_every_operator_route_refuses_a_scout`, which check that every `/operator` route depends on `require_operator`.
- **Calling FastAPI as the user:** use `lib/api-auth.ts`, which mints a JWT per request (EdDSA, 5 minutes, claims `sub`, `role`, `iss`, `aud`) server-side and is never cached. The browser never gets a token: `/api/auth/token` and the `set-auth-jwt` header are off. FastAPI verifies it against `/api/auth/jwks` (see `apps/api/CLAUDE.md`).
- **Shortlists (`lib/shortlists.ts`):** every function takes the user id from `requireUser()` and puts it in the SQL, so someone else's list reads as `not_found`, exactly like a missing one. The client sends only ids and text; the player and the score snapshot come from FastAPI (`getClubTargets`/`getPlayer`), copied unchanged with `config_version` and `as_of`. One player per list is a unique constraint. The list page sets today's rank (`getClubTargets` with `CURRENT_RANK_LIMIT`) beside the snapshot through `rankNow()`, which only compares and copies, never derives a number. Server actions (`app/shortlists/actions.ts`) call `requireUser()` themselves.
- **Env (`apps/web/.env.local`, the user edits it):** `BETTER_AUTH_SECRET`, `BETTER_AUTH_URL`, `AUTH_DATABASE_URL`.

## Working in the repo

- Install JS dependencies from the repo root (`npm install`). `apps/web` is an npm workspace with the lockfile at the root.
- Manage Python dependencies with uv inside `apps/api` (`uv add`, `uv sync`, `uv run ...`), not pip.
- Type-check the web app with `npx tsc --noEmit -p apps/web` (there's no script for it).
- Local data: `npm run db:up`, `npm run api:migrate`, `npm run web:db:migrate`, `npm run api:ingest`, then optionally `npm run api:ingest:history`. API checks: `npm run api:test` (uses the `epl_scout_test` database) and `npm run api:lint`. Web tests: `npm run web:test` (Vitest, against `epl_scout_test` as `scout_web`; refuses any database not ending in `_test`).

## Gotchas

- **Next.js 16 has breaking changes.** Read the relevant guide in `node_modules/next/dist/docs/` before writing Next.js code (see `apps/web/AGENTS.md`).
- **Node ≥ 20.19 is required.** Tailwind 4.3 loads the ESM-only `magic-string`; older Node fails with `require() of ES Module ... magic-string ... not supported`. Turbopack uses the `node` first on PATH.
- **Never read or write any `.env` file** (deny rule, which also blocks `.env.example`); ask the user to edit it. See `apps/api/CLAUDE.md`.
- **`.gitignore` ignores all `data/` and `cache/` directories and `*.csv`, `*.parquet`, `*.pkl` and `*.joblib` files repo-wide.** Narrow these rules before committing fixtures or sample data.
- **`drizzle-kit migrate` can fail silently and still exit 0** (it did when `scout_web` lacked `CREATE` on the database). After migrating, check the tables exist (`\dt auth.*` as `scout`).
- **npm may run scripts with an older Node than your shell** (22.8 here), without `--env-file-if-exists`; scripts load `.env.local` with `process.loadEnvFile` instead.
