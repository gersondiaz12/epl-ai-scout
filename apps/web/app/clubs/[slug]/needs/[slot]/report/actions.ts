"use server";

import { refresh } from "next/cache";
import type { ActionState } from "@/lib/action-state";
import { createReport } from "@/lib/api-auth";
import { requireUser } from "@/lib/session";
import { SLOTS } from "@/lib/types";

/**
 * Ask FastAPI to write (or return the cached) scouting report. Anyone can post
 * to a server action, so it checks the session itself. Only ids go to the API,
 * which builds the input from its own ranking, calls Claude and checks every
 * number before it returns a report.
 */

const UNAVAILABLE: Record<string, string> = {
  not_configured: "Reports aren't switched on yet: the API has no Claude key.",
  rejected:
    "Two drafts failed the number check, so nothing is shown. Try again later.",
  refused: "Claude declined to write this report. Try again later.",
  truncated: "The draft was cut short. Try again later.",
  unparseable: "The draft came back in the wrong format. Try again later.",
  busy: "The writing service is busy. Try again in a few minutes.",
};

export async function generateReportAction(_prev: ActionState, form: FormData): Promise<ActionState> {
  const playerId = Number(form.get("playerId"));
  const clubSlug = String(form.get("club") ?? "");
  const slot = String(form.get("slot") ?? "");
  const path = `/clubs/${clubSlug}/needs/${slot}/report/${playerId}`;
  await requireUser(path);
  if (
    !Number.isSafeInteger(playerId) ||
    playerId <= 0 ||
    !/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(clubSlug) ||
    !(SLOTS as readonly string[]).includes(slot)
  ) {
    return { status: "error", message: "That player or need wasn't found." };
  }

  const result = await createReport({ playerId, clubSlug, slot });
  if (!result.ok) {
    if (result.status === 429) {
      const minutes = result.retryAfter ? Math.ceil(result.retryAfter / 60) : null;
      return {
        status: "error",
        message: minutes
          ? `You've reached the report limit. Try again in about ${minutes} minute${minutes === 1 ? "" : "s"}.`
          : "You've reached the report limit. Try again later.",
      };
    }
    if (result.status === 404) {
      return { status: "error", message: "This player isn't in the need's ranking any more." };
    }
    if (result.status === 401) {
      return { status: "error", message: "Your session has ended. Sign in again." };
    }
    return { status: "error", message: "The report service didn't answer. Try again later." };
  }
  if (result.report.status === "ready") {
    refresh();
    return { status: "ok", message: "Report ready." };
  }
  return {
    status: "error",
    message: UNAVAILABLE[result.report.reason ?? ""] ?? "No report is available right now.",
  };
}
