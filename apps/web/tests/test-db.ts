import { drizzle } from "drizzle-orm/node-postgres";
import { Pool } from "pg";
import { appSchema } from "@/db/app-schema";
import { schema as authSchema } from "@/db/auth-schema";
import type { Db } from "@/db";

/**
 * The tests' database: epl_scout_test, as scout_web. TEST_AUTH_DATABASE_URL,
 * or AUTH_DATABASE_URL (from .env.local) with "_test" added to the database
 * name. Refuses anything not ending in "_test": the tests truncate tables.
 */
export function testDatabaseUrl(): string {
  try {
    process.loadEnvFile(".env.local");
  } catch {}
  const explicit = process.env.TEST_AUTH_DATABASE_URL;
  let url: URL;
  if (explicit) {
    url = new URL(explicit);
  } else {
    url = new URL(process.env.AUTH_DATABASE_URL ?? "postgres://scout_web:scout_web@localhost:5433/epl_scout");
    if (!url.pathname.endsWith("_test")) url.pathname = `${url.pathname}_test`;
  }
  if (!url.pathname.endsWith("_test")) {
    throw new Error(`Refusing to run tests against ${url.pathname.slice(1)}: not a *_test database.`);
  }
  return url.toString();
}

export function openTestDb(): { db: Db; pool: Pool } {
  const pool = new Pool({ connectionString: testDatabaseUrl(), max: 3 });
  const db = drizzle(pool, { schema: { ...authSchema, ...appSchema } }) as unknown as Db;
  return { db, pool };
}
