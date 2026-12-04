"use client";

import { useActionState, useEffect, useRef, useState } from "react";
import {
  createShortlistAction,
  deleteShortlistAction,
  removeEntryAction,
  renameShortlistAction,
  saveNoteAction,
} from "@/app/shortlists/actions";
import { type ActionState, IDLE } from "@/lib/action-state";

/**
 * The small forms on the shortlist pages. Each posts ids and text only; the
 * server action checks the session and that the list is yours. While a form
 * is submitting it's locked and says so; errors show next to it.
 */

function Message({ state, id }: { state: ActionState; id?: string }) {
  if (state.status === "idle") return null;
  return (
    <p
      id={id}
      role={state.status === "error" ? "alert" : "status"}
      className={state.status === "error" ? "field-error" : "text-xs text-fg-muted"}
    >
      {state.message}
    </p>
  );
}

function Spinner() {
  return (
    <span
      aria-hidden="true"
      className="size-3 animate-spin rounded-full border-2 border-current border-r-transparent"
    />
  );
}

export function CreateShortlistForm() {
  const [state, action, pending] = useActionState(createShortlistAction, IDLE);
  const formRef = useRef<HTMLFormElement>(null);
  useEffect(() => {
    if (state.status === "ok") formRef.current?.reset();
  }, [state]);
  return (
    <form ref={formRef} action={action} className="flex flex-col gap-1.5" aria-label="New shortlist">
      <label htmlFor="new-shortlist-name" className="text-xs text-fg-muted">
        New shortlist
      </label>
      <fieldset disabled={pending} className="flex flex-wrap gap-2">
        <input
          id="new-shortlist-name"
          name="name"
          className="input min-w-0 flex-1 sm:max-w-xs"
          placeholder="e.g. Right-back options"
          required
          maxLength={80}
          autoComplete="off"
          aria-invalid={state.status === "error" ? true : undefined}
          aria-describedby={state.status === "error" ? "new-shortlist-error" : undefined}
        />
        <button type="submit" className="btn btn-primary">
          {pending ? (
            <>
              <Spinner />
              Creating…
            </>
          ) : (
            "Create"
          )}
        </button>
      </fieldset>
      <Message state={state} id="new-shortlist-error" />
    </form>
  );
}

export function RenameShortlistForm({ id, name }: { id: string; name: string }) {
  const [editing, setEditing] = useState(false);
  const [state, action, pending] = useActionState(
    async (prev: ActionState, form: FormData) => {
      const next = await renameShortlistAction(prev, form);
      if (next.status === "ok") setEditing(false);
      return next;
    },
    IDLE,
  );
  if (!editing) {
    return (
      <div className="flex flex-col items-start gap-1">
        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setEditing(true)}>
          Rename
        </button>
        <Message state={state} />
      </div>
    );
  }
  return (
    <form action={action} className="flex flex-col gap-1.5" aria-label="Rename shortlist">
      <input type="hidden" name="shortlistId" value={id} />
      <label htmlFor="rename-shortlist" className="text-xs text-fg-muted">
        Name
      </label>
      <fieldset disabled={pending} className="flex flex-wrap gap-2">
        <input
          id="rename-shortlist"
          name="name"
          className="input min-w-0 flex-1 sm:w-64 sm:flex-none"
          defaultValue={name}
          required
          maxLength={80}
          autoComplete="off"
          autoFocus
        />
        <button type="submit" className="btn btn-primary btn-sm self-center">
          {pending ? <Spinner /> : null}
          Save
        </button>
        <button type="button" className="btn btn-ghost btn-sm self-center" onClick={() => setEditing(false)}>
          Cancel
        </button>
      </fieldset>
      <Message state={state} />
    </form>
  );
}

/** Delete with an inline confirmation (no browser dialog). */
export function DeleteShortlistForm({ id, name, players }: { id: string; name: string; players: number }) {
  const [confirming, setConfirming] = useState(false);
  const [state, action, pending] = useActionState(deleteShortlistAction, IDLE);
  if (!confirming) {
    return (
      <button type="button" className="btn btn-ghost btn-sm" onClick={() => setConfirming(true)}>
        Delete
      </button>
    );
  }
  return (
    <form action={action} className="form-alert flex flex-col gap-2" aria-label="Confirm delete">
      <input type="hidden" name="shortlistId" value={id} />
      <p>
        Delete &ldquo;{name}&rdquo;
        {players ? ` and its ${players === 1 ? "player" : `${players} players`}` : ""}? This can&apos;t
        be undone.
      </p>
      <fieldset disabled={pending} className="flex gap-2">
        <button type="submit" className="btn btn-primary btn-sm">
          {pending ? <Spinner /> : null}
          Delete shortlist
        </button>
        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setConfirming(false)} autoFocus>
          Keep it
        </button>
      </fieldset>
      <Message state={state} />
    </form>
  );
}

export function RemoveEntryForm({ entryId, playerName }: { entryId: string; playerName: string }) {
  const [state, action, pending] = useActionState(removeEntryAction, IDLE);
  return (
    <form action={action} className="flex flex-col items-end gap-1">
      <input type="hidden" name="entryId" value={entryId} />
      <button
        type="submit"
        className="btn btn-ghost btn-sm"
        disabled={pending}
        aria-label={`Remove ${playerName} from this shortlist`}
      >
        {pending ? "Removing…" : "Remove"}
      </button>
      <Message state={state} />
    </form>
  );
}

const NOTE_MAX = 2000;

export function NoteEditor({ entryId, note }: { entryId: string; note: string }) {
  const [state, action, pending] = useActionState(saveNoteAction, IDLE);
  const [value, setValue] = useState(note);
  const id = `note-${entryId}`;
  const length = [...value].length;
  const dirty = value.trim() !== note;
  return (
    <form action={action} className="flex flex-col gap-1.5" aria-label="Note">
      <input type="hidden" name="entryId" value={entryId} />
      <label htmlFor={id} className="text-xs text-fg-muted">
        Your note
      </label>
      <textarea
        id={id}
        name="note"
        rows={3}
        className="input h-auto min-h-20 py-2 leading-relaxed"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        maxLength={NOTE_MAX}
        aria-describedby={`${id}-count`}
        disabled={pending}
      />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span id={`${id}-count`} className="num text-xs text-fg-subtle">
          {length.toLocaleString("en-GB")} / {NOTE_MAX.toLocaleString("en-GB")}
        </span>
        <div className="flex items-center gap-2">
          {/* An error stays visible; "Saved." only while the text matches what was saved. */}
          {state.status === "error" || (state.status === "ok" && !dirty) ? (
            <Message state={state} />
          ) : null}
          {dirty && state.status !== "error" ? (
            <span className="text-xs text-fg-subtle">Unsaved changes</span>
          ) : null}
          <button type="submit" className="btn btn-secondary btn-sm" disabled={pending || !dirty}>
            {pending ? (
              <>
                <Spinner />
                Saving…
              </>
            ) : (
              "Save note"
            )}
          </button>
        </div>
      </div>
    </form>
  );
}
