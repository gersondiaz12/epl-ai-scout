"use client";

import { useActionState } from "react";
import { resolveRecordAction } from "@/app/operator/actions";
import { IDLE } from "@/lib/action-state";

/**
 * The decision form for one unmatched record: a reason, then one of
 * "Confirm match" (per candidate), "Reject all candidates" or "Out of scope".
 * Sends only the record id, the choice and the reason; the server action and
 * FastAPI check the role and validate everything again.
 */
export function ResolveRecordForm({
  recordId,
  candidates,
  outOfScopeLabel,
}: {
  recordId: number;
  candidates: { key: string; name: string }[];
  outOfScopeLabel: string;
}) {
  const [state, action, pending] = useActionState(resolveRecordAction, IDLE);
  const reasonId = `reason-${recordId}`;
  const messageId = `resolve-message-${recordId}`;
  return (
    <form action={action} className="flex flex-col gap-2" aria-label="Decide this record">
      <input type="hidden" name="recordId" value={recordId} />
      <fieldset disabled={pending} className="flex flex-col gap-2">
        <label htmlFor={reasonId} className="text-xs text-fg-muted">
          Reason (required, kept with the decision)
        </label>
        <textarea
          id={reasonId}
          name="reason"
          className="input min-h-16"
          required
          maxLength={500}
          placeholder="e.g. Same academy player, checked on the club site"
          aria-invalid={state.status === "error" ? true : undefined}
          aria-describedby={state.status !== "idle" ? messageId : undefined}
        />
        <div className="flex flex-wrap gap-2">
          {candidates.map((c) => (
            <button
              key={c.key}
              type="submit"
              name="choice"
              value={`link:${c.key}`}
              className="btn btn-primary btn-sm"
            >
              Confirm match: {c.name}
            </button>
          ))}
          {candidates.length ? (
            <button type="submit" name="choice" value="reject" className="btn btn-secondary btn-sm">
              Reject all candidates
            </button>
          ) : null}
          <button type="submit" name="choice" value="out_of_scope" className="btn btn-secondary btn-sm">
            Out of scope: {outOfScopeLabel.toLowerCase()}
          </button>
        </div>
      </fieldset>
      {pending ? (
        <p role="status" className="text-xs text-fg-muted">
          Saving the decision…
        </p>
      ) : state.status !== "idle" ? (
        <p
          id={messageId}
          role={state.status === "error" ? "alert" : "status"}
          className={state.status === "error" ? "form-alert" : "text-xs text-fg-muted"}
        >
          {state.message}
        </p>
      ) : null}
    </form>
  );
}
