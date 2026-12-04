import { defineConfig } from "drizzle-kit";

// drizzle-kit doesn't load Next's env files; read .env.local if it's there.
// Variables already in the environment win.
try {
  process.loadEnvFile(".env.local");
} catch {}

/**
 * Drizzle manages only the `auth` and `app` schemas. schemaFilter keeps drizzle-kit from
 * reading or diffing `public` (apps/api's Alembic tables), and its migration
 * journal lives in `auth` too. Apply reviewed SQL with `npm run web:db:migrate`;
 * don't `push`.
 */
export default defineConfig({
  dialect: "postgresql",
  schema: ["./db/auth-schema.ts", "./db/app-schema.ts"],
  out: "./drizzle",
  schemaFilter: ["auth", "app"],
  migrations: { schema: "auth", table: "__drizzle_migrations" },
  dbCredentials: { url: process.env.AUTH_DATABASE_URL ?? "" },
  strict: true,
  verbose: true,
});
