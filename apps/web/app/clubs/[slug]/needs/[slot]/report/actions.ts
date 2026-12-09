"use server";

import { refresh } from "next/cache";
import type { ActionState } from "@/lib/action-state";
import { createReport } from "@/lib/api-auth";
import { unavailableReason } from "@/lib/report-status";
import { requireUser } from "@/lib/session";
import { SLOTS } from "@/lib/types";

/**
 * Ask FastAPI to write (or return the cached) scouting report. Anyone can post
 * to a server action, so it checks the session itself. Only ids go to the API,
 * which builds the input from its own ranking, calls Claude and checks every
 * number before it returns a report.
 *
 * Whatever the outcome of a generation (a checked report, or two failed
 * drafts), it's stored, so the page is refreshed and shows the stored state.
 * Only answers with nothing stored (no key, the limit, a lost session) come
 * back as a message.
 */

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
  if (result.report.reason === "not_configured") {
    return { status: "error", message: unavailableReason("not_configured") };
  }
  refresh();
  return { status: "ok", message: result.report.status === "ready" ? "Report ready." : "" };
}
