"use server";

import { refresh, updateTag } from "next/cache";
import type { ActionState } from "@/lib/action-state";
import { renameArchetype, resolveUnmatched, type ResolveAction } from "@/lib/api-auth";
import { requireOperator } from "@/lib/session";

/**
 * Operators only: drop the web app's cached football data (the "football"
 * cache tag in lib/api.ts), so pages read fresh from FastAPI after an ingest.
 * The role is checked here, not just on the page: anyone can post to a
 * server action.
 */
export async function refreshFootballCache(): Promise<void> {
  await requireOperator("/operator");
  updateTag("football");
}

const REASON_MAX = 500;

/**
 * Operators only: decide one unmatched record. The form sends the record id,
 * the choice ("link:<candidate key>", "reject" or "out_of_scope") and a
 * reason; FastAPI checks the role again, that the record is still open and
 * that the key is one of its candidates, and stores the decision as a manual
 * override the matcher never overwrites.
 */
export async function resolveRecordAction(_prev: ActionState, form: FormData): Promise<ActionState> {
  await requireOperator("/operator/identity");
  const recordId = Number(form.get("recordId"));
  const choice = String(form.get("choice") ?? "");
  const reason = String(form.get("reason") ?? "").trim();
  if (!Number.isSafeInteger(recordId) || recordId <= 0) {
    return { status: "error", message: "That record wasn't found." };
  }
  if (!reason || reason.length > REASON_MAX) {
    return { status: "error", message: `Give a reason (up to ${REASON_MAX} characters).` };
  }
  let action: ResolveAction;
  let candidateKey: string | undefined;
  if (choice.startsWith("link:") && choice.length > 5 && choice.length <= 5 + 64) {
    action = "link";
    candidateKey = choice.slice(5);
  } else if (choice === "reject") {
    action = "reject-candidates";
  } else if (choice === "out_of_scope") {
    action = "out-of-scope";
  } else {
    return { status: "error", message: "Choose what to do with this record." };
  }

  const result = await resolveUnmatched(recordId, action, {
    reason,
    ...(candidateKey ? { candidate_key: candidateKey } : {}),
  });
  if (!result.ok) {
    const message =
      result.status === 409 || result.status === 422
        ? (result.detail ?? "That decision wasn't accepted.")
        : result.status === 404
          ? "That record wasn't found."
          : result.status === 401 || result.status === 403
            ? "Only operators can decide records. Sign in again."
            : "The data service didn't answer. Try again.";
    return { status: "error", message };
  }
  refresh();
  return { status: "ok", message: "Decision saved. The record closes on the next matcher run." };
}

const NAME_MAX = 40;

/**
 * Operators only: give an archetype lineage a new display name, with a reason.
 * Names are append-only (the newest wins) and never change a score. FastAPI
 * checks the role again and that the lineage exists.
 */
export async function renameArchetypeAction(_prev: ActionState, form: FormData): Promise<ActionState> {
  await requireOperator("/operator/archetypes");
  const lineageId = Number(form.get("lineageId"));
  const name = String(form.get("name") ?? "").trim();
  const reason = String(form.get("reason") ?? "").trim();
  if (!Number.isSafeInteger(lineageId) || lineageId <= 0) {
    return { status: "error", message: "That archetype wasn't found." };
  }
  if (!name || name.length > NAME_MAX) {
    return { status: "error", message: `Give a name (up to ${NAME_MAX} characters).` };
  }
  if (!reason || reason.length > REASON_MAX) {
    return { status: "error", message: `Give a reason (up to ${REASON_MAX} characters).` };
  }
  const result = await renameArchetype(lineageId, { name, reason });
  if (!result.ok) {
    const message =
      result.status === 422
        ? (result.detail ?? "That name wasn't accepted.")
        : result.status === 404
          ? "That archetype wasn't found."
          : result.status === 401 || result.status === 403
            ? "Only operators can rename archetypes. Sign in again."
            : "The data service didn't answer. Try again.";
    return { status: "error", message };
  }
  refresh();
  return { status: "ok", message: "Name saved. It shows wherever this archetype is named." };
}
