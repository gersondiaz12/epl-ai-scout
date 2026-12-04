"use server";

import { refresh } from "next/cache";
import { redirect } from "next/navigation";
import { db } from "@/db";
import type { ActionState } from "@/lib/action-state";
import { getClubTargets, getPlayer } from "@/lib/api";
import { requireUser, safeNext } from "@/lib/session";
import {
  addPlayer,
  createShortlist,
  deleteShortlist,
  type FootballApi,
  removePlayer,
  renameShortlist,
  type ShortlistError,
  setNote,
} from "@/lib/shortlists";

/**
 * Shortlist server actions. Anyone can post to a server action, so each one
 * checks the session itself (requireUser) and passes only ids and text from
 * the form to the data layer, which checks ownership in SQL and reads player
 * data and scores from FastAPI. Nothing the client sends about a player is
 * stored.
 */

const MESSAGES: Record<ShortlistError, string> = {
  not_found: "That shortlist or player entry wasn't found.",
  invalid_name: "Give the shortlist a name of 1 to 80 characters.",
  duplicate_name: "You already have a shortlist with that name.",
  invalid_note: "Keep the note to 2,000 characters or fewer.",
  invalid_player: "That isn't a valid player.",
  unknown_player: "That player isn't in the current data.",
  invalid_need: "That squad need wasn't found.",
  not_ranked: "That player isn't in this need's ranking any more. Reload the page and try again.",
  already_on_list: "Already on that shortlist.",
};

const error = (code: ShortlistError): ActionState => ({ status: "error", message: MESSAGES[code] });
const done = (message: string): ActionState => ({ status: "ok", message });

/** FastAPI reads, through the same cached calls the pages use. */
const api: FootballApi = {
  // Same arguments as the targets page, so the snapshot is the ranking the scout was shown.
  getTargets: (club, slot) => getClubTargets(club, slot),
  getPlayer,
};

const field = (form: FormData, name: string) => {
  const value = form.get(name);
  return typeof value === "string" ? value : undefined;
};

export async function createShortlistAction(_: ActionState, form: FormData): Promise<ActionState> {
  const user = await requireUser("/shortlists");
  const r = await createShortlist(db, user.id, field(form, "name"));
  if (!r.ok) return error(r.error);
  refresh();
  return done("Shortlist created.");
}

export async function renameShortlistAction(_: ActionState, form: FormData): Promise<ActionState> {
  const id = field(form, "shortlistId");
  const user = await requireUser(`/shortlists/${id ?? ""}`);
  const r = await renameShortlist(db, user.id, id, field(form, "name"));
  if (!r.ok) return error(r.error);
  refresh();
  return done("Renamed.");
}

export async function deleteShortlistAction(_: ActionState, form: FormData): Promise<ActionState> {
  const user = await requireUser("/shortlists");
  const r = await deleteShortlist(db, user.id, field(form, "shortlistId"));
  if (!r.ok) return error(r.error);
  redirect("/shortlists");
}

/**
 * Adds a player to an existing list, or to a new one named in `newName`
 * (shortlistId = "new"). With `club` and `slot`, the entry is "from" that
 * need and its score snapshot comes from FastAPI's ranking.
 */
export async function addToShortlistAction(_: ActionState, form: FormData): Promise<ActionState> {
  const user = await requireUser(safeNext(field(form, "returnTo")));
  let shortlistId = field(form, "shortlistId");
  if (shortlistId === "new") {
    const created = await createShortlist(db, user.id, field(form, "newName"));
    if (!created.ok) return error(created.error);
    shortlistId = created.value;
  }
  const club = field(form, "club");
  const slot = field(form, "slot");
  const r = await addPlayer(
    db,
    user.id,
    { shortlistId, playerId: field(form, "playerId"), need: club || slot ? { club, slot } : null },
    api,
  );
  if (!r.ok) {
    if (r.error === "already_on_list") refresh();
    return error(r.error);
  }
  refresh();
  return done(`Added to ${r.value.listName}.`);
}

export async function removeEntryAction(_: ActionState, form: FormData): Promise<ActionState> {
  const user = await requireUser("/shortlists");
  const r = await removePlayer(db, user.id, field(form, "entryId"));
  if (!r.ok) return error(r.error);
  refresh();
  return done("Removed.");
}

export async function saveNoteAction(_: ActionState, form: FormData): Promise<ActionState> {
  const user = await requireUser("/shortlists");
  const r = await setNote(db, user.id, field(form, "entryId"), field(form, "note") ?? "");
  if (!r.ok) return error(r.error);
  refresh();
  return done("Saved.");
}
