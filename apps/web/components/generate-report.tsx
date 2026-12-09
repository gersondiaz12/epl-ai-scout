"use client";

import { useRouter } from "next/navigation";
import { useActionState, useEffect, useState } from "react";
import { generateReportAction } from "@/app/clubs/[slug]/needs/[slot]/report/actions";
import { IDLE } from "@/lib/action-state";
import { formatDateTime, formatNumber } from "@/lib/format";
import { IN_PROGRESS, type ReportProgress, unavailableReason } from "@/lib/report-status";
import type { ReportStatus } from "@/lib/types";

const POLL_MS = 2000;

/**
 * Every state of a report that isn't a checked, final one: none yet, being
 * written, being retried after a failed draft, or unavailable. The state is
 * the one FastAPI stored (report_attempts), read on load and polled from
 * /api/reports/status while a generation runs, whether it was started here,
 * in another tab or by another scout. No draft ever reaches this component:
 * only a report that passed the number check is shown, by the page.
 */
export function GenerateReport({
  playerId,
  clubSlug,
  slot,
  name,
  initial,
}: {
  playerId: number;
  clubSlug: string;
  slot: string;
  name: string;
  initial: ReportProgress;
}) {
  const router = useRouter();
  const [state, action, pending] = useActionState(generateReportAction, IDLE);
  const [live, setLive] = useState<ReportProgress | null>(null);
  const running = pending || IN_PROGRESS.includes(initial.status);

  useEffect(() => {
    if (!running) return;
    let stopped = false;
    const q = new URLSearchParams({ player: String(playerId), club: clubSlug, slot });
    const tick = async () => {
      try {
        const r = await fetch(`/api/reports/status?${q}`, { cache: "no-store" });
        if (!r.ok || stopped) return;
        const next = (await r.json()) as ReportProgress;
        if (stopped) return;
        setLive(next);
        // A run we didn't start has finished: reload to show what was stored.
        if (!pending && !IN_PROGRESS.includes(next.status)) router.refresh();
      } catch {
        // Keep the last known state; the next tick tries again.
      }
    };
    const id = setInterval(tick, POLL_MS);
    void tick();
    return () => {
      stopped = true;
      clearInterval(id);
    };
  }, [running, pending, playerId, clubSlug, slot, router]);

  // While our own request runs, the lookup may not see it yet (it's still
  // building the facts), so anything but "retrying" reads as the first draft.
  const liveRunning = live && IN_PROGRESS.includes(live.status) ? live.status : null;
  const phase: ReportStatus = pending
    ? liveRunning === "retrying"
      ? "retrying"
      : "generating"
    : (liveRunning ?? initial.status);

  if (phase === "generating" || phase === "retrying") {
    return <Progress phase={phase} ownRequest={pending} />;
  }

  const unavailable = phase === "unavailable";
  return (
    <section className="panel" aria-labelledby="report-state">
      <div className="flex flex-col gap-3 px-4 py-6">
        <h2 id="report-state" className="font-semibold">
          {unavailable ? "Report unavailable" : "No report yet for this player and need"}
        </h2>
        {unavailable ? (
          <div className="flex max-w-prose flex-col gap-1">
            <p>{unavailableReason(initial.reason)}</p>
            <p className="text-sm text-fg-muted">
              Last attempt {formatDateTime(initial.attempted_at)}
              {initial.attempt_number ? (
                <>
                  , draft <span className="num">{formatNumber(initial.attempt_number)}</span>
                </>
              ) : null}
              . Only a report whose every number passes the check is ever shown. Trying again
              writes a new draft and counts towards your report limit.
            </p>
          </div>
        ) : (
          <p className="max-w-prose text-fg-muted">
            Claude can write a short report explaining why the ranking engine placed {name} where
            it did, using only this player&apos;s figures for the need. Every number is checked
            against those figures before anything is shown; if a draft fails twice, no report is
            shown. Reports are saved, and a new one is written only when the figures change.
          </p>
        )}
        <form action={action} className="flex flex-col items-start gap-2">
          <input type="hidden" name="playerId" value={playerId} />
          <input type="hidden" name="club" value={clubSlug} />
          <input type="hidden" name="slot" value={slot} />
          <button type="submit" className="btn btn-primary">
            {unavailable ? "Try again" : "Write report"}
          </button>
          {state.status === "error" ? (
            <p role="alert" className="form-alert">
              {state.message}
            </p>
          ) : null}
        </form>
      </div>
    </section>
  );
}

type Step = { label: string; state: "writing" | "failed" | "waiting" };

function Progress({ phase, ownRequest }: { phase: "generating" | "retrying"; ownRequest: boolean }) {
  const retrying = phase === "retrying";
  const steps: Step[] = [
    { label: "First draft", state: retrying ? "failed" : "writing" },
    { label: "Second draft", state: retrying ? "writing" : "waiting" },
  ];
  return (
    <section className="panel" aria-labelledby="report-state" aria-busy="true">
      <div className="flex flex-col gap-3 px-4 py-6">
        <h2 id="report-state" className="font-semibold">
          {retrying ? "Retrying the report" : "Writing the report"}
        </h2>
        <p role="status" aria-live="polite" className="max-w-prose">
          {retrying
            ? "The first draft failed the number check, so it isn't shown. Claude is writing a second draft with the failures named."
            : "Claude is writing a draft, then every number in it is checked against this player's figures."}
        </p>
        <ol className="flex flex-col gap-2 text-sm">
          {steps.map((s) => (
            <li key={s.label} className="flex flex-wrap items-center gap-2">
              <StepMark state={s.state} />
              <span className="font-medium">{s.label}</span>
              <span className="text-fg-muted">
                {s.state === "writing"
                  ? "Writing and checking every number…"
                  : s.state === "failed"
                    ? "Failed the number check. Not shown."
                    : "Only if the first draft fails the check."}
              </span>
            </li>
          ))}
        </ol>
        <p className="max-w-prose text-xs text-fg-muted">
          {ownRequest
            ? "This can take up to a minute. Nothing is shown until every number passes; if the second draft fails too, no report is shown."
            : "Another request is writing this report. This page updates when it finishes."}
        </p>
      </div>
    </section>
  );
}

function StepMark({ state }: { state: Step["state"] }) {
  if (state === "writing") {
    return (
      <span
        aria-hidden="true"
        className="size-3 animate-spin rounded-full border-2 border-current border-r-transparent"
      />
    );
  }
  return <span className="tag">{state === "failed" ? "Failed" : "Waiting"}</span>;
}
