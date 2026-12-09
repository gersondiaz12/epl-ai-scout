"use client";

import { useActionState } from "react";
import { renameArchetypeAction } from "@/app/operator/actions";
import { IDLE } from "@/lib/action-state";

/**
 * Rename one archetype lineage: a display name and a required reason. Sends
 * only the lineage id and the text; the server action and FastAPI check the
 * role and validate again. A name never changes a score.
 */
export function RenameArchetypeForm({ lineageId, current }: { lineageId: number; current: string }) {
  const [state, action, pending] = useActionState(renameArchetypeAction, IDLE);
  const nameId = `archetype-name-${lineageId}`;
  const reasonId = `archetype-reason-${lineageId}`;
  const messageId = `archetype-message-${lineageId}`;
  const describedBy = state.status !== "idle" ? messageId : undefined;
  return (
    <form action={action} className="flex flex-col gap-2" aria-label={`Rename ${current}`}>
      <input type="hidden" name="lineageId" value={lineageId} />
      <fieldset disabled={pending} className="flex flex-col gap-2">
        <label htmlFor={nameId} className="text-xs text-fg-muted">
          New name (up to 40 characters)
        </label>
        <input
          id={nameId}
          name="name"
          className="input"
          required
          maxLength={40}
          defaultValue={current}
          aria-invalid={state.status === "error" ? true : undefined}
          aria-describedby={describedBy}
        />
        <label htmlFor={reasonId} className="text-xs text-fg-muted">
          Reason (required, kept with the name)
        </label>
        <textarea
          id={reasonId}
          name="reason"
          className="input min-h-16"
          required
          maxLength={500}
          placeholder="e.g. Scouts call this an attacking full-back"
          aria-invalid={state.status === "error" ? true : undefined}
          aria-describedby={describedBy}
        />
        <div>
          <button type="submit" className="btn btn-primary btn-sm">
            Save name
          </button>
        </div>
      </fieldset>
      {pending ? (
        <p role="status" className="text-xs text-fg-muted">
          Saving the name…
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
