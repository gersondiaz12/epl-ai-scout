"use client";

import { useActionState } from "react";
import { generateReportAction } from "@/app/clubs/[slug]/needs/[slot]/report/actions";
import { IDLE } from "@/lib/action-state";

/**
 * "Write report": posts only ids; FastAPI builds the input from its ranking,
 * asks Claude, and checks every number before returning anything. Writing can
 * take a minute, so the button stays locked and says so.
 */
export function GenerateReport({
  playerId,
  clubSlug,
  slot,
}: {
  playerId: number;
  clubSlug: string;
  slot: string;
}) {
  const [state, action, pending] = useActionState(generateReportAction, IDLE);
  return (
    <form action={action} className="flex flex-col items-start gap-2">
      <input type="hidden" name="playerId" value={playerId} />
      <input type="hidden" name="club" value={clubSlug} />
      <input type="hidden" name="slot" value={slot} />
      <button type="submit" className="btn btn-primary" disabled={pending} aria-describedby="report-status">
        {pending ? (
          <>
            <span
              aria-hidden="true"
              className="size-3 animate-spin rounded-full border-2 border-current border-r-transparent"
            />
            Writing and checking…
          </>
        ) : (
          "Write report"
        )}
      </button>
      <p id="report-status" role="status" className="text-xs text-fg-muted" aria-live="polite">
        {pending ? "This can take up to a minute. Every number is checked before it's shown." : null}
      </p>
      {state.status === "error" ? (
        <p role="alert" className="form-alert">
          {state.message}
        </p>
      ) : null}
    </form>
  );
}
