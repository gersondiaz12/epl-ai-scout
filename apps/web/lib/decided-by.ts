import "server-only";
import { inArray } from "drizzle-orm";
import type { Db } from "@/db";
import { user } from "@/db/auth-schema";

/**
 * Who made a match decision, for display. Console decisions are stored by
 * FastAPI as "operator:<user id>" (the JWT's sub); apps/web owns the user
 * table, so it turns the id into the account's name here. CLI decisions keep
 * the name given with --by.
 */
export async function deciderNames(db: Db, decidedBy: string[]): Promise<Map<string, string>> {
  const ids = [...new Set(decidedBy.filter((d) => d.startsWith("operator:")).map((d) => d.slice(9)))];
  const rows = ids.length
    ? await db.select({ id: user.id, name: user.name }).from(user).where(inArray(user.id, ids))
    : [];
  const names = new Map(rows.map((r) => [r.id, r.name]));
  return new Map(
    decidedBy.map((d) => {
      if (!d.startsWith("operator:")) return [d, `${d} (command line)`];
      return [d, names.get(d.slice(9)) ?? "A deleted account"];
    }),
  );
}
