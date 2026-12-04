/**
 * apps/web's product tables, in the `app` schema (auth tables are in `auth`).
 * Owned by apps/web and managed with Drizzle; apps/api never touches them.
 *
 * Shortlists reference players only by apps/api's stable `players.id`. There's
 * no foreign key across apps: a player is checked through the API when added.
 */
import { sql } from "drizzle-orm";
import {
  check,
  integer,
  jsonb,
  pgSchema,
  text,
  timestamp,
  unique,
  uniqueIndex,
} from "drizzle-orm/pg-core";
import { user } from "./auth-schema";
import type { ShortlistSnapshot } from "@/lib/types";

export const app = pgSchema("app");

/** Limits, shared by the database checks and the server-side validation. */
export const SHORTLIST_NAME_MAX = 80;
export const NOTE_MAX = 2000;

export const shortlist = app.table(
  "shortlist",
  {
    id: text("id").primaryKey(), // random UUID
    userId: text("user_id")
      .notNull()
      .references(() => user.id, { onDelete: "cascade" }),
    name: text("name").notNull(),
    createdAt: timestamp("created_at", { withTimezone: true }).defaultNow().notNull(),
    updatedAt: timestamp("updated_at", { withTimezone: true }).defaultNow().notNull(),
  },
  (t) => [
    // One user can't have two lists with the same name (ignoring case).
    uniqueIndex("shortlist_user_name_unique").on(t.userId, sql`lower(${t.name})`),
    check(
      "shortlist_name_length",
      sql`char_length(${t.name}) between 1 and ${sql.raw(String(SHORTLIST_NAME_MAX))} and ${t.name} = btrim(${t.name})`,
    ),
  ],
);

export const shortlistPlayer = app.table(
  "shortlist_player",
  {
    id: text("id").primaryKey(), // random UUID
    shortlistId: text("shortlist_id")
      .notNull()
      .references(() => shortlist.id, { onDelete: "cascade" }),
    playerId: integer("player_id").notNull(), // apps/api players.id
    note: text("note").default("").notNull(),
    // The squad need it was added from, if any; the snapshot is set exactly when these are.
    clubSlug: text("club_slug"),
    slot: text("slot"),
    snapshot: jsonb("snapshot").$type<ShortlistSnapshot>(),
    addedAt: timestamp("added_at", { withTimezone: true }).defaultNow().notNull(),
    noteUpdatedAt: timestamp("note_updated_at", { withTimezone: true }),
  },
  (t) => [
    // The same player can't be on one list twice (also the index for a list's entries).
    unique("shortlist_player_unique").on(t.shortlistId, t.playerId),
    check("shortlist_player_note_length", sql`char_length(${t.note}) <= ${sql.raw(String(NOTE_MAX))}`),
    check("shortlist_player_id_positive", sql`${t.playerId} > 0`),
    check(
      "shortlist_player_need_complete",
      sql`(${t.clubSlug} is null) = (${t.slot} is null) and (${t.slot} is null) = (${t.snapshot} is null)`,
    ),
  ],
);

export const appSchema = { shortlist, shortlistPlayer };
