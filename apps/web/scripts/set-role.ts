/**
 * Set a user's role: npm run web:user:role -- <email> <scout|operator>
 *
 * Roles change only here, never from the app: sign-up always makes a scout,
 * and the client can't set the field. The user's sessions are deleted in the
 * same transaction, so they sign in again with the new role at once. (A JWT
 * already issued to FastAPI lives at most 5 more minutes.)
 */
import { eq } from "drizzle-orm";
import { drizzle } from "drizzle-orm/node-postgres";
import { Pool } from "pg";
import { ROLES, type Role, session, user } from "../db/auth-schema";

// AUTH_DATABASE_URL from .env.local unless already set (Node >= 21.7).
try {
  process.loadEnvFile(".env.local");
} catch {}

async function main() {
  const [email, role] = process.argv.slice(2);
  if (!email || !ROLES.includes(role as Role)) {
    console.error(`Usage: npm run web:user:role -- <email> <${ROLES.join("|")}>`);
    process.exit(2);
  }
  const pool = new Pool({ connectionString: process.env.AUTH_DATABASE_URL });
  const db = drizzle(pool);
  try {
    const result = await db.transaction(async (tx) => {
      const [found] = await tx
        .update(user)
        .set({ role: role as Role })
        .where(eq(user.email, email.toLowerCase()))
        .returning({ id: user.id });
      if (!found) return null;
      const ended = await tx
        .delete(session)
        .where(eq(session.userId, found.id))
        .returning({ id: session.id });
      return ended.length;
    });
    if (result === null) {
      console.error(`No user with email ${email}.`);
      process.exitCode = 1;
    } else {
      console.log(`${email} is now ${role}; ${result} session(s) signed out.`);
    }
  } finally {
    await pool.end();
  }
}

main();
