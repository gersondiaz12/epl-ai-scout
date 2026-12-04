"use client";

import { useActionState, useEffect, useRef, useState } from "react";
import { addToShortlistAction } from "@/app/shortlists/actions";
import { type ActionState, IDLE } from "@/lib/action-state";

type Props = {
  playerId: number;
  playerName: string;
  /** The squad need the scout is looking at; the server snapshots its ranking. */
  need?: { club: string; slot: string };
  /** The scout's own lists, from the server. */
  lists: { id: string; name: string }[];
  /** Names of the scout's lists this player is already on. */
  onLists: string[];
  /** Where to come back to if the session has expired. */
  returnTo: string;
};

/**
 * "Add to shortlist": pick one of your lists or name a new one. Posts only
 * ids (list, player, need) to the server, which checks the list is yours and
 * takes the player and scores from FastAPI. Built on <details> so it opens
 * before hydration; closes on outside click and Escape like the other menus.
 */
export function AddToShortlist({ playerId, playerName, need, lists, onLists, returnTo }: Props) {
  // null = the default: your most recently updated list (lists come newest first).
  const [choice, setChoice] = useState<string | null>(null);
  const selected = choice ?? lists[0]?.id ?? "new";
  const [state, action, pending] = useActionState(
    async (prev: ActionState, form: FormData) => {
      const next = await addToShortlistAction(prev, form);
      if (next.status === "ok") setChoice(null); // a new list becomes the default
      return next;
    },
    IDLE,
  );
  const ref = useRef<HTMLDetailsElement>(null);
  const idBase = `add-${playerId}`;

  useEffect(() => {
    const details = ref.current;
    if (!details) return;
    const onPointerDown = (e: PointerEvent) => {
      if (details.open && !details.contains(e.target as Node)) details.open = false;
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && details.open) {
        details.open = false;
        details.querySelector("summary")?.focus();
      }
    };
    document.addEventListener("pointerdown", onPointerDown);
    details.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      details.removeEventListener("keydown", onKeyDown);
    };
  }, []);

  return (
    <div className="flex flex-col items-end gap-1">
      <details ref={ref} className="menu">
        <summary className="btn btn-secondary btn-sm whitespace-nowrap">
          Add to shortlist
          <span aria-hidden="true" className="text-fg-subtle">
            ▾
          </span>
        </summary>
        <div className="menu__panel p-3 max-sm:fixed max-sm:inset-x-4 max-sm:top-[calc(var(--header-h)+0.5rem)] max-sm:w-auto">
          <form action={action} className="flex flex-col gap-3" aria-label={`Add ${playerName} to a shortlist`}>
            <input type="hidden" name="playerId" value={playerId} />
            <input type="hidden" name="returnTo" value={returnTo} />
            {need ? (
              <>
                <input type="hidden" name="club" value={need.club} />
                <input type="hidden" name="slot" value={need.slot} />
              </>
            ) : null}
            <fieldset disabled={pending} className="flex flex-col gap-3">
              <div className="flex flex-col gap-1.5">
                <label htmlFor={`${idBase}-list`} className="text-xs text-fg-muted">
                  Shortlist
                </label>
                <select
                  id={`${idBase}-list`}
                  name="shortlistId"
                  className="input"
                  value={selected}
                  onChange={(e) => setChoice(e.target.value)}
                >
                  {lists.map((l) => (
                    <option key={l.id} value={l.id}>
                      {l.name}
                    </option>
                  ))}
                  <option value="new">New shortlist…</option>
                </select>
              </div>
              {selected === "new" ? (
                <div className="flex flex-col gap-1.5">
                  <label htmlFor={`${idBase}-name`} className="text-xs text-fg-muted">
                    New shortlist name
                  </label>
                  <input
                    id={`${idBase}-name`}
                    name="newName"
                    className="input"
                    required
                    maxLength={80}
                    autoComplete="off"
                  />
                </div>
              ) : null}
              {need ? (
                <p className="text-xs text-fg-subtle">
                  Saves this player&apos;s rank and component scores as they are now.
                </p>
              ) : null}
              <button type="submit" className="btn btn-primary btn-sm">
                {pending ? (
                  <>
                    <span
                      aria-hidden="true"
                      className="size-3 animate-spin rounded-full border-2 border-current border-r-transparent"
                    />
                    Adding…
                  </>
                ) : (
                  "Add"
                )}
              </button>
            </fieldset>
            {state.status !== "idle" ? (
              <p
                role={state.status === "error" ? "alert" : "status"}
                className={state.status === "error" ? "field-error" : "text-xs text-fg-muted"}
              >
                {state.message}
              </p>
            ) : null}
          </form>
        </div>
      </details>
      <p className="text-xs text-fg-muted" aria-live="polite">
        {onLists.length ? `On ${onLists.join(", ")}` : ""}
      </p>
    </div>
  );
}
