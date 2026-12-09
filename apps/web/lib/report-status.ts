import type { ReportStatus } from "./types";

/**
 * Plain-language copy for a report's stored state (FastAPI's lookup reads it
 * from report_attempts). Shared by the page, the status route and the client.
 */

/** Why the last generation ended without a report, by stored validation status. */
export const UNAVAILABLE_REASONS: Record<string, string> = {
  rejected: "The draft failed the number check twice, so it isn't shown.",
  refused: "Claude declined to write this report.",
  truncated: "The draft was cut off before it finished.",
  unparseable: "The draft came back in the wrong format.",
  busy: "The writing service was busy or didn't answer.",
  unvalidated:
    "The only draft was written before numbers were checked, so it isn't shown.",
  missing: "The checked report couldn't be found.",
  not_configured: "Reports aren't switched on yet: the API has no Claude key.",
};

export function unavailableReason(reason: string | null | undefined): string {
  return UNAVAILABLE_REASONS[reason ?? ""] ?? "No checked report is available.";
}

/** States in which a generation is running for this player and need. */
export const IN_PROGRESS: readonly ReportStatus[] = ["generating", "retrying"];

/** What the status route returns: the state only, never a draft. */
export type ReportProgress = {
  status: ReportStatus;
  reason: string | null;
  attempt_number: number | null;
  attempted_at: string | null;
};

/** Short labels for a generation's stored validation status, for the history list. */
export const VALIDATION_LABELS: Record<string, string> = {
  passed: "Numbers checked",
  rejected: "Failed number check",
  refused: "Declined",
  truncated: "Cut short",
  unparseable: "Wrong format",
  api_error: "Service busy",
  unvalidated: "Not checked",
};

export function validationLabel(status: string): string {
  return VALIDATION_LABELS[status] ?? status;
}
