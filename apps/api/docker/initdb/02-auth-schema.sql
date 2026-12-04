-- The `auth` schema for apps/web (Better Auth, managed with Drizzle), kept
-- apart from the football tables in `public` (apps/api, managed with Alembic).
--
-- Runs by itself when the db volume is first created. On an existing volume,
-- run it once (it's safe to repeat):
--   docker compose exec db psql -U scout -d epl_scout -f /docker-entrypoint-initdb.d/02-auth-schema.sql
--
-- scout_web is apps/web's login. It owns `auth` and can't read `public`, so
-- apps/web can only reach football data through FastAPI, and a Drizzle
-- migration can't touch a football table. The password is for the local
-- Docker database only, like scout's in docker-compose.yml.

DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'scout_web') THEN
    CREATE ROLE scout_web LOGIN PASSWORD 'scout_web';
  END IF;
END
$$;
ALTER ROLE scout_web SET search_path = auth;

\connect epl_scout
CREATE SCHEMA IF NOT EXISTS auth AUTHORIZATION scout_web;
-- Drizzle's migrator always runs CREATE SCHEMA IF NOT EXISTS for its journal,
-- and Postgres checks this privilege even when the schema exists.
GRANT CREATE ON DATABASE epl_scout TO scout_web;
-- Postgres grants USAGE on `public` to every role; take it back so
-- scout_web can't even list the football tables.
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO scout;

-- The test database gets the same layout, so the API tests can check that
-- Alembic ignores the auth schema.
\connect epl_scout_test
CREATE SCHEMA IF NOT EXISTS auth AUTHORIZATION scout_web;
GRANT CREATE ON DATABASE epl_scout_test TO scout_web;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO scout;
