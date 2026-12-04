import { drizzle } from "drizzle-orm/node-postgres";
import { migrate } from "drizzle-orm/node-postgres/migrator";
import { Pool } from "pg";
import { testDatabaseUrl } from "./test-db";

/** Bring epl_scout_test up to date with the real Drizzle migrations, once per run. */
export default async function setup() {
  const pool = new Pool({ connectionString: testDatabaseUrl() });
  try {
    await migrate(drizzle(pool), {
      migrationsFolder: "./drizzle",
      migrationsSchema: "auth",
      migrationsTable: "__drizzle_migrations",
    });
  } finally {
    await pool.end();
  }
}
