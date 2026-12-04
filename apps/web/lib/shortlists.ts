import "server-only";
import { randomUUID } from "node:crypto";
import { and, count, desc, eq, inArray, sql } from "drizzle-orm";
import type { Db } from "@/db";
import { NOTE_MAX, SHORTLIST_NAME_MAX, shortlist, shortlistPlayer } from "@/db/app-schema";
import { snapshotFromTargets } from "./shortlist-snapshot";
import { SLOTS, type ClubTargets, type ShortlistSnapshot } from "./types";

/**
 * Shortlists: the data layer. Every function takes the signed-in user's id
 * (from requireUser(), never from the client) and puts it in the SQL, so a
 * list or entry that isn't yours reads exactly like one that doesn't exist
 * ("not_found"). Player data and scores come from FastAPI through `api`,
 * never from the request.
 */

export type ShortlistError =
  | "not_found"
  | "invalid_name"
  | "duplicate_name"
  | "invalid_note"
  | "invalid_player"
  | "unknown_player"
  | "invalid_need"
  | "not_ranked"
  | "already_on_list";

export type Result<T = null> = { ok: true; value: T } | { ok: false; error: ShortlistError };

const ok = <T>(value: T): Result<T> => ({ ok: true, value });
const fail = (error: ShortlistError): Result<never> => ({ ok: false, error });

/** The API reads addPlayer needs; injected so tests can stub FastAPI. */
export type FootballApi = {
  getTargets: (club: string, slot: string) => Promise<ClubTargets | null>;
  getPlayer: (id: string) => Promise<{ id: number } | null>;
};

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const SLUG = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;

export const isId = (value: unknown): value is string => typeof value === "string" && UUID.test(value);

/** Code points, to match Postgres char_length. */
const length = (value: string) => [...value].length;

/** A list name, trimmed: 1–80 characters, no control characters. */
export function cleanName(raw: unknown): string | null {
  if (typeof raw !== "string") return null;
  const name = raw.trim().replace(/\s+/g, " ");
  if (!name || length(name) > SHORTLIST_NAME_MAX || /[\u0000-\u001f\u007f]/.test(name)) return null;
  return name;
}

/** A note, trimmed: at most 2,000 characters (empty clears it). */
export function cleanNote(raw: unknown): string | null {
  if (typeof raw !== "string") return null;
  const note = raw.trim();
  return length(note) <= NOTE_MAX ? note : null;
}

/** Postgres error code from a Drizzle/pg error, e.g. "23505" (unique violation). */
function pgCode(error: unknown): string | undefined {
  const e = error as { code?: string; cause?: { code?: string } };
  return e?.cause?.code ?? e?.code;
}

const owned = (userId: string, id: string) => and(eq(shortlist.id, id), eq(shortlist.userId, userId));

/** An entry condition that also requires its list to belong to userId. */
const ownedEntry = (userId: string, entryId: string) =>
  and(
    eq(shortlistPlayer.id, entryId),
    inArray(
      shortlistPlayer.shortlistId,
      sql`(select ${shortlist.id} from ${shortlist} where ${shortlist.userId} = ${userId})`,
    ),
  );

async function touch(db: Db, listId: string) {
  await db.update(shortlist).set({ updatedAt: new Date() }).where(eq(shortlist.id, listId));
}

// ---------- Reads ----------

export type ShortlistSummary = { id: string; name: string; players: number; updatedAt: Date };

export async function listShortlists(db: Db, userId: string): Promise<ShortlistSummary[]> {
  return db
    .select({
      id: shortlist.id,
      name: shortlist.name,
      updatedAt: shortlist.updatedAt,
      players: count(shortlistPlayer.id),
    })
    .from(shortlist)
    .leftJoin(shortlistPlayer, eq(shortlistPlayer.shortlistId, shortlist.id))
    .where(eq(shortlist.userId, userId))
    .groupBy(shortlist.id)
    .orderBy(desc(shortlist.updatedAt), shortlist.name);
}

export type ShortlistEntry = {
  id: string;
  playerId: number;
  note: string;
  clubSlug: string | null;
  slot: string | null;
  snapshot: ShortlistSnapshot | null;
  addedAt: Date;
  noteUpdatedAt: Date | null;
};

export type ShortlistDetail = {
  id: string;
  name: string;
  createdAt: Date;
  updatedAt: Date;
  entries: ShortlistEntry[];
};

/** One of the user's lists with its entries, newest first; null if not theirs. */
export async function getShortlist(
  db: Db,
  userId: string,
  id: string,
): Promise<ShortlistDetail | null> {
  if (!isId(id)) return null;
  const [list] = await db
    .select({
      id: shortlist.id,
      name: shortlist.name,
      createdAt: shortlist.createdAt,
      updatedAt: shortlist.updatedAt,
    })
    .from(shortlist)
    .where(owned(userId, id));
  if (!list) return null;
  const entries = await db
    .select({
      id: shortlistPlayer.id,
      playerId: shortlistPlayer.playerId,
      note: shortlistPlayer.note,
      clubSlug: shortlistPlayer.clubSlug,
      slot: shortlistPlayer.slot,
      snapshot: shortlistPlayer.snapshot,
      addedAt: shortlistPlayer.addedAt,
      noteUpdatedAt: shortlistPlayer.noteUpdatedAt,
    })
    .from(shortlistPlayer)
    .where(eq(shortlistPlayer.shortlistId, list.id))
    .orderBy(desc(shortlistPlayer.addedAt), shortlistPlayer.id);
  return { ...list, entries };
}

/** For each of these players, the names of the user's lists they're already on. */
export async function memberships(
  db: Db,
  userId: string,
  playerIds: number[],
): Promise<Map<number, string[]>> {
  const map = new Map<number, string[]>();
  if (!playerIds.length) return map;
  const rows = await db
    .select({ playerId: shortlistPlayer.playerId, name: shortlist.name })
    .from(shortlistPlayer)
    .innerJoin(shortlist, eq(shortlist.id, shortlistPlayer.shortlistId))
    .where(and(eq(shortlist.userId, userId), inArray(shortlistPlayer.playerId, playerIds)))
    .orderBy(shortlist.name);
  for (const r of rows) map.set(r.playerId, [...(map.get(r.playerId) ?? []), r.name]);
  return map;
}

// ---------- Lists ----------

export async function createShortlist(db: Db, userId: string, rawName: unknown): Promise<Result<string>> {
  const name = cleanName(rawName);
  if (!name) return fail("invalid_name");
  const id = randomUUID();
  try {
    await db.insert(shortlist).values({ id, userId, name });
  } catch (error) {
    if (pgCode(error) === "23505") return fail("duplicate_name");
    throw error;
  }
  return ok(id);
}

export async function renameShortlist(
  db: Db,
  userId: string,
  id: unknown,
  rawName: unknown,
): Promise<Result> {
  if (!isId(id)) return fail("not_found");
  const name = cleanName(rawName);
  if (!name) return fail("invalid_name");
  try {
    const rows = await db
      .update(shortlist)
      .set({ name, updatedAt: new Date() })
      .where(owned(userId, id))
      .returning({ id: shortlist.id });
    return rows.length ? ok(null) : fail("not_found");
  } catch (error) {
    if (pgCode(error) === "23505") return fail("duplicate_name");
    throw error;
  }
}

/** Deletes the list and (cascade) its entries. */
export async function deleteShortlist(db: Db, userId: string, id: unknown): Promise<Result> {
  if (!isId(id)) return fail("not_found");
  const rows = await db.delete(shortlist).where(owned(userId, id)).returning({ id: shortlist.id });
  return rows.length ? ok(null) : fail("not_found");
}

// ---------- Entries ----------

export type AddInput = {
  shortlistId: unknown;
  playerId: unknown;
  /** The squad need it's added from, if any: the score snapshot comes from its ranking. */
  need?: { club: unknown; slot: unknown } | null;
};

/**
 * Adds a player. With a need, the player must be in that need's ranking as
 * FastAPI returns it, and their row becomes the snapshot; without one, the
 * player must exist in FastAPI. The client only names ids; every fact comes
 * from the API.
 */
export async function addPlayer(
  db: Db,
  userId: string,
  input: AddInput,
  api: FootballApi,
): Promise<Result<{ entryId: string; listName: string }>> {
  const { shortlistId } = input;
  if (!isId(shortlistId)) return fail("not_found");
  const playerId = typeof input.playerId === "string" ? Number(input.playerId) : input.playerId;
  if (typeof playerId !== "number" || !Number.isSafeInteger(playerId) || playerId <= 0) {
    return fail("invalid_player");
  }

  const [list] = await db
    .select({ id: shortlist.id, name: shortlist.name })
    .from(shortlist)
    .where(owned(userId, shortlistId));
  if (!list) return fail("not_found");

  let need: { clubSlug: string; slot: string; snapshot: ShortlistSnapshot } | null = null;
  if (input.need) {
    const { club, slot } = input.need;
    if (
      typeof club !== "string" ||
      !SLUG.test(club) ||
      typeof slot !== "string" ||
      !(SLOTS as readonly string[]).includes(slot)
    ) {
      return fail("invalid_need");
    }
    const targets = await api.getTargets(club, slot);
    if (!targets) return fail("invalid_need");
    const snapshot = snapshotFromTargets(targets, playerId);
    if (!snapshot) return fail("not_ranked");
    need = { clubSlug: targets.club.slug, slot: targets.slot, snapshot };
  } else if (!(await api.getPlayer(String(playerId)))) {
    return fail("unknown_player");
  }

  const entryId = randomUUID();
  let inserted: { id: string }[];
  try {
    inserted = await db
      .insert(shortlistPlayer)
      .values({
        id: entryId,
        shortlistId: list.id,
        playerId,
        clubSlug: need?.clubSlug ?? null,
        slot: need?.slot ?? null,
        snapshot: need?.snapshot ?? null,
      })
      .onConflictDoNothing({ target: [shortlistPlayer.shortlistId, shortlistPlayer.playerId] })
      .returning({ id: shortlistPlayer.id });
  } catch (error) {
    // The list was deleted between the check and the insert.
    if (pgCode(error) === "23503") return fail("not_found");
    throw error;
  }
  if (!inserted.length) return fail("already_on_list");
  await touch(db, list.id);
  return ok({ entryId, listName: list.name });
}

export async function removePlayer(db: Db, userId: string, entryId: unknown): Promise<Result> {
  if (!isId(entryId)) return fail("not_found");
  const rows = await db
    .delete(shortlistPlayer)
    .where(ownedEntry(userId, entryId))
    .returning({ shortlistId: shortlistPlayer.shortlistId });
  if (!rows.length) return fail("not_found");
  await touch(db, rows[0].shortlistId);
  return ok(null);
}

export async function setNote(
  db: Db,
  userId: string,
  entryId: unknown,
  rawNote: unknown,
): Promise<Result> {
  if (!isId(entryId)) return fail("not_found");
  const note = cleanNote(rawNote);
  if (note === null) return fail("invalid_note");
  const rows = await db
    .update(shortlistPlayer)
    .set({ note, noteUpdatedAt: new Date() })
    .where(ownedEntry(userId, entryId))
    .returning({ shortlistId: shortlistPlayer.shortlistId });
  if (!rows.length) return fail("not_found");
  await touch(db, rows[0].shortlistId);
  return ok(null);
}
