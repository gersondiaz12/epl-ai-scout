/**
 * The shortlist data layer against epl_scout_test: ownership, one player per
 * list, snapshots from the API, validation and cascades. FastAPI is stubbed.
 */
import { randomUUID } from "node:crypto";
import { eq, sql } from "drizzle-orm";
import { afterAll, beforeEach, describe, expect, it, vi } from "vitest";
import { shortlist, shortlistPlayer } from "@/db/app-schema";
import { user } from "@/db/auth-schema";
import {
  addPlayer,
  createShortlist,
  deleteShortlist,
  type FootballApi,
  getShortlist,
  listShortlists,
  memberships,
  removePlayer,
  renameShortlist,
  setNote,
} from "@/lib/shortlists";
import { candidate, targets } from "./fixtures";
import { openTestDb } from "./test-db";

const { db, pool } = openTestDb();
const A = "user-a";
const B = "user-b";

/** FastAPI stub: the fixture ranking for thinfold/RB, and players 101–105. */
function api(overrides: Partial<FootballApi> = {}): FootballApi {
  return {
    getTargets: vi.fn(async (club: string, slot: string) =>
      club === "thinfold" && slot === "RB" ? targets() : null,
    ),
    getPlayer: vi.fn(async (id: string) =>
      ["101", "102", "103", "104", "105"].includes(id) ? { id: Number(id) } : null,
    ),
    ...overrides,
  };
}

async function rowCounts() {
  const [lists] = await db.select({ n: sql<number>`count(*)::int` }).from(shortlist);
  const [entries] = await db.select({ n: sql<number>`count(*)::int` }).from(shortlistPlayer);
  return { lists: lists.n, entries: entries.n };
}

async function newList(userId: string, name: string): Promise<string> {
  const r = await createShortlist(db, userId, name);
  if (!r.ok) throw new Error(r.error);
  return r.value;
}

async function addFromNeed(userId: string, listId: string, playerId: number, stub = api()) {
  return addPlayer(db, userId, { shortlistId: listId, playerId, need: { club: "thinfold", slot: "RB" } }, stub);
}

beforeEach(async () => {
  await db.execute(sql`truncate app.shortlist, auth."user" cascade`);
  const now = new Date();
  await db.insert(user).values([
    { id: A, name: "Scout A", email: "a@example.test", createdAt: now, updatedAt: now },
    { id: B, name: "Scout B", email: "b@example.test", createdAt: now, updatedAt: now },
  ]);
});

afterAll(async () => {
  await db.execute(sql`truncate app.shortlist, auth."user" cascade`);
  await pool.end();
});

describe("lists", () => {
  it("creates, lists, renames and deletes your own list", async () => {
    const id = await newList(A, "  RB   options ");
    expect(await listShortlists(db, A)).toMatchObject([{ id, name: "RB options", players: 0 }]);
    expect(await renameShortlist(db, A, id, "Right-backs")).toEqual({ ok: true, value: null });
    expect((await getShortlist(db, A, id))?.name).toBe("Right-backs");
    expect(await deleteShortlist(db, A, id)).toEqual({ ok: true, value: null });
    expect(await listShortlists(db, A)).toEqual([]);
  });

  it("rejects empty, blank, over-long and control-character names", async () => {
    for (const name of ["", "   ", "x".repeat(81), "bell\u0007", "zero\u0000", 42, null]) {
      expect(await createShortlist(db, A, name)).toEqual({ ok: false, error: "invalid_name" });
    }
    expect((await createShortlist(db, A, "x".repeat(80))).ok).toBe(true);
    // Whitespace runs, tabs and newlines included, become one space.
    const tabbed = await newList(A, "tab\there\nnow");
    expect((await getShortlist(db, A, tabbed))?.name).toBe("tab here now");
  });

  it("keeps list names unique per user, ignoring case, but not across users", async () => {
    const id = await newList(A, "Targets");
    expect(await createShortlist(db, A, "TARGETS")).toEqual({ ok: false, error: "duplicate_name" });
    const other = await newList(A, "Other");
    expect(await renameShortlist(db, A, other, "targets")).toEqual({ ok: false, error: "duplicate_name" });
    expect((await createShortlist(db, B, "Targets")).ok).toBe(true);
    expect((await getShortlist(db, A, id))?.name).toBe("Targets");
  });

  it("returns not_found for ids that aren't UUIDs", async () => {
    expect(await getShortlist(db, A, "1 or 1=1")).toBeNull();
    expect(await renameShortlist(db, A, "../x", "Name")).toEqual({ ok: false, error: "not_found" });
    expect(await deleteShortlist(db, A, 5)).toEqual({ ok: false, error: "not_found" });
  });
});

describe("ownership: scout B can't read or change scout A's list", () => {
  it("every read and write on A's list or entry is not_found for B, and nothing changes", async () => {
    const listId = await newList(A, "A's list");
    const added = await addFromNeed(A, listId, 101);
    if (!added.ok) throw new Error(added.error);
    const entryId = added.value.entryId;
    await setNote(db, A, entryId, "A's private note");
    const before = await getShortlist(db, A, listId);
    const counts = await rowCounts();
    const stub = api();

    expect(await getShortlist(db, B, listId)).toBeNull();
    expect(await listShortlists(db, B)).toEqual([]);
    expect((await memberships(db, B, [101])).size).toBe(0);
    expect(await renameShortlist(db, B, listId, "Hijacked")).toEqual({ ok: false, error: "not_found" });
    expect(await deleteShortlist(db, B, listId)).toEqual({ ok: false, error: "not_found" });
    expect(await addFromNeed(B, listId, 102, stub)).toEqual({ ok: false, error: "not_found" });
    expect(await addPlayer(db, B, { shortlistId: listId, playerId: 104 }, stub)).toEqual({
      ok: false,
      error: "not_found",
    });
    expect(await removePlayer(db, B, entryId)).toEqual({ ok: false, error: "not_found" });
    expect(await setNote(db, B, entryId, "overwritten")).toEqual({ ok: false, error: "not_found" });

    // The ownership check runs before any API call.
    expect(stub.getTargets).not.toHaveBeenCalled();
    expect(stub.getPlayer).not.toHaveBeenCalled();
    expect(await rowCounts()).toEqual(counts);
    expect(await getShortlist(db, A, listId)).toEqual(before);
  });
});

describe("adding players", () => {
  it("from a need: stores the API's ranking row as the snapshot", async () => {
    const listId = await newList(A, "RB");
    const stub = api();
    const r = await addFromNeed(A, listId, 103, stub);
    expect(r).toMatchObject({ ok: true, value: { listName: "RB" } });
    expect(stub.getTargets).toHaveBeenCalledWith("thinfold", "RB");
    const [entry] = (await getShortlist(db, A, listId))!.entries;
    expect(entry).toMatchObject({ playerId: 103, clubSlug: "thinfold", slot: "RB", note: "" });
    const row = targets().candidates[2];
    expect(entry.snapshot).toMatchObject({
      rank: 3,
      score: 0.8,
      candidates_total: 41,
      config_version: "abc123def456",
      as_of: "2026-12-04",
      components: row.components,
    });
  });

  it("from a need: rejects a player the ranking doesn't include, and a bad need", async () => {
    const listId = await newList(A, "RB");
    expect(await addFromNeed(A, listId, 999)).toEqual({ ok: false, error: "not_ranked" });
    expect(
      await addPlayer(db, A, { shortlistId: listId, playerId: 101, need: { club: "thinfold", slot: "XX" } }, api()),
    ).toEqual({ ok: false, error: "invalid_need" });
    expect(
      await addPlayer(db, A, { shortlistId: listId, playerId: 101, need: { club: "../etc", slot: "RB" } }, api()),
    ).toEqual({ ok: false, error: "invalid_need" });
    expect(
      await addPlayer(db, A, { shortlistId: listId, playerId: 101, need: { club: "nowhere", slot: "RB" } }, api()),
    ).toEqual({ ok: false, error: "invalid_need" });
    expect((await rowCounts()).entries).toBe(0);
  });

  it("without a need: the player must exist in the API, and there's no snapshot", async () => {
    const listId = await newList(A, "Watch");
    expect(await addPlayer(db, A, { shortlistId: listId, playerId: 999 }, api())).toEqual({
      ok: false,
      error: "unknown_player",
    });
    for (const bad of [0, -3, 1.5, "12a", null]) {
      expect(await addPlayer(db, A, { shortlistId: listId, playerId: bad }, api())).toEqual({
        ok: false,
        error: "invalid_player",
      });
    }
    expect((await addPlayer(db, A, { shortlistId: listId, playerId: "104" }, api())).ok).toBe(true);
    const [entry] = (await getShortlist(db, A, listId))!.entries;
    expect(entry).toMatchObject({ playerId: 104, clubSlug: null, slot: null, snapshot: null });
  });

  it("never stores the same player twice on one list, but allows them on another", async () => {
    const one = await newList(A, "One");
    const two = await newList(A, "Two");
    const first = await addFromNeed(A, one, 101);
    if (!first.ok) throw new Error(first.error);
    await setNote(db, A, first.value.entryId, "keep me");
    const original = (await getShortlist(db, A, one))!.entries[0];

    expect(await addFromNeed(A, one, 101)).toEqual({ ok: false, error: "already_on_list" });
    expect(await addPlayer(db, A, { shortlistId: one, playerId: 101 }, api())).toEqual({
      ok: false,
      error: "already_on_list",
    });
    expect((await getShortlist(db, A, one))!.entries).toEqual([original]);
    expect((await addFromNeed(A, two, 101)).ok).toBe(true);
    expect((await memberships(db, A, [101])).get(101)).toEqual(["One", "Two"]);

    // The database enforces it too.
    await expect(
      db.insert(shortlistPlayer).values({ id: randomUUID(), shortlistId: one, playerId: 101 }),
    ).rejects.toThrow();
  });

  it("keeps the snapshot from the moment it was added", async () => {
    const listId = await newList(A, "RB");
    await addFromNeed(A, listId, 102);
    const stored = (await getShortlist(db, A, listId))!.entries[0].snapshot;
    // The ranking changes later: player 102 drops to fourth.
    const later = api({
      getTargets: vi.fn(async () =>
        targets([candidate(1, 101, "Ann Able", 0.9), candidate(4, 102, "Ben Bold", 0.5)]),
      ),
    });
    expect(await addFromNeed(A, listId, 102, later)).toEqual({ ok: false, error: "already_on_list" });
    expect((await getShortlist(db, A, listId))!.entries[0].snapshot).toEqual(stored);
    expect(stored?.rank).toBe(2);
  });

  it("the database rejects a half-filled need", async () => {
    const listId = await newList(A, "RB");
    await expect(
      db.insert(shortlistPlayer).values({ id: randomUUID(), shortlistId: listId, playerId: 5, clubSlug: "x", slot: "RB" }),
    ).rejects.toThrow();
  });
});

describe("removing and notes", () => {
  it("removes your entry and sets, clears and limits notes", async () => {
    const listId = await newList(A, "RB");
    const r = await addFromNeed(A, listId, 101);
    if (!r.ok) throw new Error(r.error);
    const id = r.value.entryId;

    expect(await setNote(db, A, id, "  Quick, good on the ball.  ")).toEqual({ ok: true, value: null });
    let entry = (await getShortlist(db, A, listId))!.entries[0];
    expect(entry.note).toBe("Quick, good on the ball.");
    expect(entry.noteUpdatedAt).toBeInstanceOf(Date);

    expect(await setNote(db, A, id, "é".repeat(2000))).toEqual({ ok: true, value: null });
    expect(await setNote(db, A, id, "é".repeat(2001))).toEqual({ ok: false, error: "invalid_note" });
    expect(await setNote(db, A, id, "")).toEqual({ ok: true, value: null });
    entry = (await getShortlist(db, A, listId))!.entries[0];
    expect(entry.note).toBe("");

    expect(await removePlayer(db, A, id)).toEqual({ ok: true, value: null });
    expect(await removePlayer(db, A, id)).toEqual({ ok: false, error: "not_found" });
    expect((await getShortlist(db, A, listId))!.entries).toEqual([]);
  });
});

describe("cascades", () => {
  it("deleting a list deletes its entries; deleting a user deletes their lists", async () => {
    const one = await newList(A, "One");
    await addFromNeed(A, one, 101);
    await addFromNeed(A, one, 102);
    await deleteShortlist(db, A, one);
    expect(await rowCounts()).toEqual({ lists: 0, entries: 0 });

    const two = await newList(A, "Two");
    await addFromNeed(A, two, 101);
    await newList(B, "B's");
    await db.delete(user).where(eq(user.id, A));
    expect(await rowCounts()).toEqual({ lists: 1, entries: 0 });
  });
});
