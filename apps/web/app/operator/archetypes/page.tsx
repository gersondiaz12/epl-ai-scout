import type { Metadata } from "next";
import { Suspense } from "react";
import { OperatorLoading } from "@/components/operator-loading";
import { RenameArchetypeForm } from "@/components/rename-archetype-form";
import { NotAvailable } from "@/components/ui/not-available";
import { db } from "@/db";
import { getArchetypes } from "@/lib/api-auth";
import { deciderNames } from "@/lib/decided-by";
import { formatDateTime, formatDelta, formatNumber } from "@/lib/format";
import { requireOperator } from "@/lib/session";
import type { Archetype, ArchetypeFit, ArchetypeGroupMetrics } from "@/lib/types";

// Generic title: scouts get a 404 here, and the tab title shouldn't say the page exists.
export const metadata: Metadata = { title: "EPL AI Scout" };

const GROUPS = [
  { key: "DEF", label: "Defenders" },
  { key: "MID", label: "Midfielders" },
  { key: "FWD", label: "Forwards" },
] as const;

const METRICS: { key: string; label: string }[] = [
  { key: "xg", label: "xG" },
  { key: "xa", label: "xA" },
  { key: "tackles", label: "Tackles" },
  { key: "cbi", label: "Clearances, blocks and interceptions" },
  { key: "recoveries", label: "Recoveries" },
];

export default function ArchetypesPage() {
  return (
    <Suspense fallback={<OperatorLoading label="Loading archetypes…" />}>
      <Content />
    </Suspense>
  );
}

async function Content() {
  // Checked here, not only in the layout: layouts don't re-render on navigation.
  await requireOperator("/operator/archetypes");
  const { fit, archetypes } = await getArchetypes();
  const who = await deciderNames(
    db,
    archetypes.flatMap((a) => a.names.map((n) => n.decided_by)),
  );

  return (
    <>
      <header className="flex flex-col gap-1">
        <h1 className="text-xl font-semibold sm:text-2xl">Archetypes</h1>
        <p className="max-w-prose text-fg-muted">
          Playstyle groups within each position, clustered from the style vectors (xG, xA, tackles,
          clearances, blocks and interceptions, and recoveries per 90, compared within the
          position). Each player belongs to the nearest centre. Names come from each centre&apos;s
          most distinctive measures; a new name is for display only and never changes a score.
        </p>
      </header>

      {fit ? (
        <>
          <FitSummary fit={fit} />
          {GROUPS.map((g) => (
            <GroupSection
              key={g.key}
              label={g.label}
              metrics={fit.metrics[g.key]}
              archetypes={archetypes.filter((a) => a.position === g.key)}
              who={who}
            />
          ))}
        </>
      ) : (
        <div className="panel px-4 py-6 text-fg-muted">
          No archetypes yet. Run <code className="font-mono text-xs">npm run api:archetypes:fit</code>.
        </div>
      )}
    </>
  );
}

function FitSummary({ fit }: { fit: ArchetypeFit }) {
  return (
    <section className="panel px-4 py-3 text-sm" aria-label="Fit">
      <p className="cluster [--cluster-gap:0.5rem]">
        <span className="font-semibold">
          Fit <span className="num">{fit.id}</span>
        </span>
        <span className="tag">{fit.is_active ? "Active" : "Not active"}</span>
        <span className="tag">{fit.passed ? "Passed its checks" : "Failed its checks"}</span>
        <span className="text-fg-muted">
          Style build <span className="num">{fit.vector_version_id}</span> · fitted{" "}
          <time dateTime={fit.fitted_at}>{formatDateTime(fit.fitted_at)}</time>
        </span>
      </p>
      {fit.is_active ? null : (
        <p className="mt-1 text-fg-muted">
          Rankings don&apos;t use a fit until it&apos;s activated and the tactical-fit flag is on.
        </p>
      )}
    </section>
  );
}

function GroupSection({
  label,
  metrics: m,
  archetypes,
  who,
}: {
  label: string;
  metrics: ArchetypeGroupMetrics | undefined;
  archetypes: Archetype[];
  who: Map<string, string>;
}) {
  const id = `group-${label.toLowerCase()}`;
  return (
    <section className="flex flex-col gap-3" aria-labelledby={id}>
      <div className="flex flex-col gap-1">
        <h2 id={id} className="font-semibold">
          {label}
        </h2>
        {m ? (
          <p className="text-xs text-fg-muted">
            <span className="num">{formatNumber(m.n)}</span> players ·{" "}
            <span className="num">{formatNumber(m.k)}</span> groups · separation{" "}
            <span className="num">{formatNumber(m.silhouette, 3)}</span> (shuffled data{" "}
            <span className="num">{formatNumber(m.shuffled_silhouette, 3)}</span>) · season-to-season
            stability {m.ari === null ? <NotAvailable /> : <span className="num">{formatNumber(m.ari, 3)}</span>}{" "}
            · {m.passed ? "passed" : "failed"} its checks
          </p>
        ) : (
          <p className="text-xs text-fg-muted">Not clustered in this fit.</p>
        )}
      </div>
      {archetypes.length ? (
        <ol className="flex flex-col gap-3">
          {archetypes.map((a) => (
            <ArchetypeCard key={a.lineage_id} archetype={a} who={who} />
          ))}
        </ol>
      ) : (
        <div className="panel px-4 py-6 text-fg-muted">No archetypes for {label.toLowerCase()}.</div>
      )}
    </section>
  );
}

function ArchetypeCard({ archetype: a, who }: { archetype: Archetype; who: Map<string, string> }) {
  const headingId = `archetype-${a.lineage_id}`;
  const order = new Map(a.distinctive.map((d, i) => [d.metric, i]));
  const rows = [...METRICS].sort((x, y) => (order.get(x.key) ?? 99) - (order.get(y.key) ?? 99));
  return (
    <li>
      <article className="panel" aria-labelledby={headingId}>
        <div className="panel-header flex-wrap items-start">
          <div className="flex min-w-0 flex-col gap-1">
            <h3 id={headingId} className="font-semibold break-words">
              {a.name}
            </h3>
            <p className="cluster text-xs text-fg-muted [--cluster-gap:0.375rem]">
              <span>
                <span className="num">{formatNumber(a.size)}</span> players
              </span>
              {a.name !== a.default_name ? <span>Default name: {a.default_name}</span> : null}
              {a.in_use ? null : <span className="tag">Not used: the group failed its checks</span>}
            </p>
          </div>
        </div>
        <div className="table-scroll">
          <table className="data-table">
            <caption className="sr-only">Centre of {a.name}, most distinctive measure first</caption>
            <thead>
              <tr>
                <th scope="col">Measure</th>
                <th scope="col" className="text-right">
                  Per 90
                </th>
                <th scope="col" className="text-right">
                  vs position (z)
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const z = a.centroid_z[r.key];
                const p90 = a.centroid_per90[r.key];
                return (
                  <tr key={r.key}>
                    <th scope="row" className="font-normal">
                      {r.label}
                    </th>
                    <td className="num text-right">{p90 === undefined ? <NotAvailable /> : formatNumber(p90, 2)}</td>
                    <td className="num text-right">{z === undefined ? <NotAvailable /> : formatDelta(z, 2)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {a.names.length ? (
          <div className="flex flex-col gap-1 border-t border-border px-4 py-3 text-sm">
            <h4 className="eyebrow">Name history, newest first</h4>
            <ul className="flex flex-col gap-1">
              {a.names.map((n, i) => (
                <li key={`${n.decided_at}-${i}`}>
                  <span className="font-medium">{n.name}</span>{" "}
                  <span className="text-fg-muted">
                    by {who.get(n.decided_by) ?? n.decided_by} on{" "}
                    <time dateTime={n.decided_at}>{formatDateTime(n.decided_at)}</time>. &ldquo;{n.reason}&rdquo;
                  </span>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
        <div className="border-t border-border p-4">
          <details>
            <summary className="cursor-pointer text-sm text-fg-muted hover:text-fg">Rename</summary>
            <div className="pt-3">
              <RenameArchetypeForm lineageId={a.lineage_id} current={a.name} />
            </div>
          </details>
        </div>
      </article>
    </li>
  );
}
