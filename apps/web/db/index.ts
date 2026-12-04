import "server-only";
import { drizzle } from "drizzle-orm/node-postgres";
import { Pool } from "pg";
import { appSchema } from "./app-schema";
import { schema as authSchema } from "./auth-schema";

/**
 * apps/web's own database connection, as the scout_web role: it owns the
 * `auth` and `app` schemas and can't read the football tables (those come from FastAPI).
 * The pool connects lazily, so `next build` never needs the database.
 */
export const pool = new Pool({ connectionString: process.env.AUTH_DATABASE_URL, max: 5 });
export const db = drizzle(pool, { schema: { ...authSchema, ...appSchema } });
export type Db = typeof db;
