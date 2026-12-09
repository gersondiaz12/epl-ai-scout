import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { OperatorLoading } from "@/components/operator-loading";
import { ResolveRecordForm } from "@/components/resolve-record-form";
import { NotAvailable } from "@/components/ui/not-available";
import { db } from "@/db";
import { ApiAuthError, getMatchDecisions, getUnmatchedQueue } from "@/lib/api-auth";
import { deciderNames } from "@/lib/decided-by";
import { formatDate, formatDateTime, formatNumber, MISSING } from "@/lib/format";
import {
  DECISION_LABELS,
  FAILED_ON_LABELS,
  label,
  OUT_OF_SCOPE_LABELS,
  REASON_LABELS,
  SIDE_LABELS,
} from "@/lib/identity-labels";
import { requireOperator } from "@/lib/session";
import type { MatchDecision, UnmatchedCandidate, UnmatchedRecord } from "@/lib/types";

// Generic title: scouts get a 404 here, and the tab title shouldn't say the page exists.
export const metadata: Metadata = { title: "EPL AI Scout" };

type Props = PageProps<"/operator/identity">;

export default function IdentityPage({ searchParams }: Props) {
  return (
    <Suspense fallback={<OperatorLoading label="Loading the review queue…" />}>
      <Content searchParams={searchParams} />
    </Suspense>
  );
}

async function Content({ searchParams }: Pick<Props, "searchParams">) {
  // Checked here, not only in the layout: layouts don't re-render on navigation.
  await requireOperator("/operator/identity");
  const raw = (await searchParams).source;
  const source = typeof raw === "string" && /^[a-z_]{1,32}$/.test(raw) ? raw : undefined;
  if (raw !== undefined && !source) notFound();

  const [queue, decisions] = await Promise.all([
    getUnmatchedQueue(source).catch((e) => {
      if (e instanceof ApiAuthError && e.status === 404) return null; // unknown source
      throw e;
    }),
    getMatchDecisions(source),
  ]);
  if (!queue) notFound();
  const who = await deciderNames(db, [
    ...queue.items.flatMap((r) => r.decisions.map((d) => d.decided_by)),
    ...decisions.map((d) => d.decided_by),
  ]);
  const allOpen = queue.sources.reduce((n, s) => n + s.open, 0);

  return (
    <>
      <header className="flex flex-col gap-1">
        <h1 className="text-xl font-semibold sm:text-2xl">Identity</h1>
        <p className="max-w-prose text-fg-muted">
          Records the matcher couldn&apos;t link, newest first. A decision is a manual override:
          it applies at once, and the matcher never overwrites it. The record leaves this list on
          the next matcher run.
        </p>
      </header>

      <nav aria-label="Filter by source">
        <ul className="flex flex-wrap gap-1">
          <SourceLink href="/operator/identity" current={!source} label="All sources" open={allOpen} />
          {queue.sources.map((s) => (
            <SourceLink
              key={s.source}
              href={`/operator/identity?source=${s.source}`}
              current={source === s.source}
              label={s.source}
              open={s.open}
            />
          ))}
        </ul>
      </nav>

      <section className="flex flex-col gap-3" aria-labelledby="queue-heading">
        <h2 id="queue-heading" className="font-semibold">
          {queue.total > queue.items.length ? (
            <>
              Newest <span className="num">{formatNumber(queue.items.length)}</span> of{" "}
            </>
          ) : null}
          <span className="num">{formatNumber(queue.total)}</span> open{" "}
          {queue.total === 1 ? "record" : "records"}
        </h2>
        {queue.items.length ? (
          <ol className="flex flex-col gap-3">
            {queue.items.map((r) => (
              <RecordCard key={r.id} record={r} who={who} />
            ))}
          </ol>
        ) : (
          <div className="panel px-4 py-6 text-fg-muted">
            Nothing to review{source ? ` for ${source}` : ""}: every record is linked or decided.
          </div>
        )}
      </section>

      <DecisionHistory decisions={decisions} who={who} />
    </>
  );
}

function SourceLink({ href, current, label, open }: { href: string; current: boolean; label: string; open: number }) {
  return (
    <li>
      <Link href={href} className="menu__item rounded-md px-3" aria-current={current ? "page" : undefined}>
        {label} <span className="num text-fg-muted">{formatNumber(open)}</span>
      </Link>
    </li>
  );
}

/** "Same" when a candidate's value equals the record's, as text (never colour alone). */
function Same({ a, b }: { a: string | null; b: string | null }) {
  if (!a || !b) return null;
  return a.trim().toLowerCase() === b.trim().toLowerCase() ? <span className="tag ml-2">Same</span> : null;
}

function Value({ v }: { v: string | null }) {
  return v ? <>{v}</> : <NotAvailable />;
}

function Ident({ playerId, externalId }: { playerId: number | null; externalId: string | null }) {
  if (playerId !== null) {
    return (
      <Link href={`/players/${playerId}`} className="link">
        Player {playerId}
      </Link>
    );
  }
  return externalId ? <code className="font-mono text-xs">{externalId}</code> : <>{MISSING}</>;
}

function RecordCard({ record: r, who }: { record: UnmatchedRecord; who: Map<string, string> }) {
  const headingId = `record-${r.id}`;
  const cands = r.candidates;
  const outOfScope = OUT_OF_SCOPE_LABELS[r.side] ?? "Out of scope";
  return (
    <li>
      <article className="panel" aria-labelledby={headingId}>
        <div className="panel-header flex-wrap items-start">
          <div className="flex min-w-0 flex-col gap-1">
            <h3 id={headingId} className="font-semibold break-words">
              {r.name}
            </h3>
            <p className="cluster text-xs text-fg-muted [--cluster-gap:0.375rem]">
              <span className="tag">{SIDE_LABELS[r.side] ?? r.side}</span>
              <span>
                {r.source} · {r.dataset}
              </span>
              <span aria-hidden="true">·</span>
              <span>First queued {formatDateTime(r.first_seen_at)}</span>
            </p>
          </div>
        </div>
        <p className="border-b border-border px-4 py-2 text-sm">
          <span className="text-fg-muted">Why it wasn&apos;t matched: </span>
          {label(REASON_LABELS, r.reason)}
        </p>

        <div className="table-scroll">
          <table className="data-table">
            <caption className="sr-only">
              {r.name} compared with {cands.length} candidate{cands.length === 1 ? "" : "s"}
            </caption>
            <thead>
              <tr>
                <th scope="col" className="w-28">
                  <span className="sr-only">Field</span>
                </th>
                <th scope="col">This record</th>
                {cands.map((c, i) => (
                  <th key={c.key} scope="col">
                    Candidate {i + 1}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              <Row label="Name" record={<Value v={r.name} />} cands={cands} cell={(c) => (
                <>
                  <Value v={c.name} />
                  <Same a={r.name} b={c.name} />
                </>
              )} />
              <Row label="Born" record={r.birth_date ? formatDate(r.birth_date) : <NotAvailable />} cands={cands} cell={(c) => (
                <>
                  {c.birth_date ? formatDate(c.birth_date) : <NotAvailable />}
                  <Same a={r.birth_date} b={c.birth_date} />
                </>
              )} />
              <Row label="Club" record={<Value v={r.club_name} />} cands={cands} cell={(c) => (
                <>
                  <Value v={c.club} />
                  <Same a={r.club_name} b={c.club} />
                </>
              )} />
              <Row
                label="Id"
                record={<Ident playerId={r.player_id} externalId={r.external_id} />}
                cands={cands}
                cell={(c) => <Ident playerId={c.player_id} externalId={c.player_id === null ? c.key : null} />}
              />
              <Row
                label="Name score"
                record={<>{MISSING}</>}
                cands={cands}
                cell={(c) => (c.score === null ? <>{MISSING}</> : <span className="num">{formatNumber(c.score, 3)}</span>)}
              />
              <Row
                label="Failed on"
                record={<>{MISSING}</>}
                cands={cands}
                cell={(c) =>
                  c.claimed_by ? (
                    <>Also a candidate for {c.claimed_by.length} other players</>
                  ) : (
                    <>{label(FAILED_ON_LABELS, c.failed_on) ?? MISSING}</>
                  )
                }
              />
            </tbody>
          </table>
        </div>
        {cands.length ? null : (
          <p className="px-4 py-2 text-xs text-fg-muted">The matcher found no candidates for this record.</p>
        )}

        {r.decisions.length ? (
          <div className="flex flex-col gap-1 border-t border-border px-4 py-3 text-sm" role="status">
            <h4 className="eyebrow">Decided, waiting for the next matcher run</h4>
            <ul className="flex flex-col gap-1">
              {r.decisions.map((d) => (
                <li key={d.id}>
                  <DecisionLine decision={d} who={who} />
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        <div className="border-t border-border p-4">
          {r.decisions.length ? (
            <details>
              <summary className="cursor-pointer text-sm text-fg-muted hover:text-fg">
                Change the decision
              </summary>
              <div className="pt-3">
                <ResolveRecordForm
                  recordId={r.id}
                  candidates={cands.map((c) => ({ key: c.key, name: c.name ?? c.key }))}
                  outOfScopeLabel={outOfScope}
                />
              </div>
            </details>
          ) : (
            <ResolveRecordForm
              recordId={r.id}
              candidates={cands.map((c) => ({ key: c.key, name: c.name ?? c.key }))}
              outOfScopeLabel={outOfScope}
            />
          )}
        </div>
      </article>
    </li>
  );
}

function Row({
  label: title,
  record,
  cands,
  cell,
}: {
  label: string;
  record: React.ReactNode;
  cands: UnmatchedCandidate[];
  cell: (c: UnmatchedCandidate) => React.ReactNode;
}) {
  return (
    <tr>
      <th scope="row" className="w-28 font-normal whitespace-nowrap text-fg-muted">
        {title}
      </th>
      <td>{record}</td>
      {cands.map((c) => (
        <td key={c.key}>{cell(c)}</td>
      ))}
    </tr>
  );
}

function decisionTarget(d: MatchDecision): string {
  if (d.decision === "no_match") return d.player_name ?? (d.external_id ? `source id ${d.external_id}` : "");
  return `${d.player_name ?? `player ${d.player_id}`} ↔ source id ${d.external_id}`;
}

function DecisionLine({ decision: d, who }: { decision: MatchDecision; who: Map<string, string> }) {
  return (
    <span>
      <span className="font-medium">{DECISION_LABELS[d.decision] ?? d.decision}</span>: {decisionTarget(d)}{" "}
      <span className="text-fg-muted">
        by {who.get(d.decided_by) ?? d.decided_by} on{" "}
        <time dateTime={d.decided_at}>{formatDateTime(d.decided_at)}</time>. &ldquo;{d.reason}&rdquo;
      </span>
    </span>
  );
}

/** In force, withdrawn (by a later withdrawal note), replaced, or a withdrawal itself. */
function status(d: MatchDecision, all: MatchDecision[]): string {
  if (d.withdrawal) return "Withdrawal";
  if (d.active) return "In force";
  return all.some((n) => n.withdrawal && n.withdraws === d.id) ? "Withdrawn" : "Replaced";
}

function DecisionHistory({ decisions, who }: { decisions: MatchDecision[]; who: Map<string, string> }) {
  return (
    <section className="panel" aria-labelledby="history-heading">
      <div className="panel-header">
        <h2 id="history-heading" className="font-semibold">
          Decision history
        </h2>
        <span className="text-xs text-fg-muted">Newest first, superseded decisions included</span>
      </div>
      {decisions.length ? (
        <div className="table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">When</th>
                <th scope="col">Who</th>
                <th scope="col">Decision</th>
                <th scope="col">Players and records</th>
                <th scope="col">Reason</th>
                <th scope="col">Status</th>
              </tr>
            </thead>
            <tbody>
              {decisions.map((d) => (
                <tr key={d.id}>
                  <td className="whitespace-nowrap">
                    <time dateTime={d.decided_at}>{formatDateTime(d.decided_at)}</time>
                  </td>
                  <td>{who.get(d.decided_by) ?? d.decided_by}</td>
                  <td className="whitespace-nowrap">
                    {d.withdrawal ? "Withdrew a decision" : (DECISION_LABELS[d.decision] ?? d.decision)}{" "}
                    <span className="text-xs text-fg-muted">({d.source})</span>
                  </td>
                  <td>{decisionTarget(d)}</td>
                  <td className="min-w-48">{d.reason}</td>
                  <td>
                    <span className="tag">{status(d, decisions)}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="px-4 py-6 text-fg-muted">No decisions yet.</p>
      )}
    </section>
  );
}
