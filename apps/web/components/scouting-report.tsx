import { citationsByField, citeReport, factId, type Piece } from "@/lib/report-citations";
import { type FactGroup, type FactRow, groupFacts } from "@/lib/report-facts";
import { formatDate } from "@/lib/format";
import type { ReportFacts, ReportDraft, ScoutingReport } from "@/lib/types";

/** Where a validated report came from: the check, ranking, rules and model. */
export function ReportMeta({ report }: { report: ScoutingReport }) {
  return (
    <div className="flex flex-col gap-2">
      <p className="cluster text-xs text-fg-muted [--cluster-gap:0.5rem]">
        <span className="tag">Numbers checked</span>
        <span>Ranking of {formatDate(report.as_of)}</span>
        <span aria-hidden="true">·</span>
        <span>
          Rules version <code className="font-mono">{report.config_version}</code>
        </span>
        <span aria-hidden="true">·</span>
        <span>
          Written by {report.model_served} on {formatDate(report.generated_at)}
        </span>
      </p>
      <p className="max-w-prose text-sm text-fg-muted">
        The ranking engine decided this player&apos;s place and scores; Claude only explains
        them. Before this report was shown, every number in it was checked against the figures
        under Sources (written as a correctly rounded value of one of them, about the right
        player). Select a number to see its source.
      </p>
    </div>
  );
}

/**
 * A validated scouting report beside the figures it was written from. Every
 * number in the prose links to its source row (and back), numbered in reading
 * order. The prose is shown exactly as the API returned it; the source values
 * are the stored facts, formatted with lib/format. Nothing is computed here.
 */
export function ScoutingReportView({ draft, facts }: { draft: ReportDraft; facts: ReportFacts }) {
  const cited = citeReport(draft);
  const groups = groupFacts(facts);
  const byField = citationsByField(cited.citations);
  const labels = new Map<string, string>();
  for (const g of groups) {
    for (const r of [...g.rows, ...(g.component ? [g.component.score, g.component.weight, g.component.adds] : [])]) {
      labels.set(r.field, g.component ? `${g.title}: ${r.label}` : r.label);
    }
  }

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,26rem)] lg:items-start">
      <article className="panel" aria-labelledby="report-headline">
        <div className="flex flex-col gap-4 p-4 sm:p-6">
          <h2 id="report-headline" className="text-lg font-semibold leading-snug">
            <Prose pieces={cited.headline} labels={labels} />
          </h2>
          <p className="leading-relaxed">
            <Prose pieces={cited.summary} labels={labels} />
          </p>
          <Points title="Strengths" items={cited.strengths} labels={labels} />
          {cited.concerns.length ? (
            <Points title="Concerns" items={cited.concerns} labels={labels} />
          ) : (
            <div className="flex flex-col gap-1.5">
              <h3 className="eyebrow">Concerns</h3>
              <p className="text-sm text-fg-muted">None raised from these figures.</p>
            </div>
          )}
        </div>
      </article>

      <aside
        className="panel lg:sticky lg:top-[calc(var(--header-h)+1rem)] lg:max-h-[calc(100dvh-var(--header-h)-2rem)] lg:overflow-y-auto"
        aria-labelledby="sources-heading"
      >
        <div className="panel-header">
          <h2 id="sources-heading" className="font-semibold">
            Sources
          </h2>
          <span className="text-xs text-fg-muted">
            <span className="num">{cited.citations.length}</span> numbers cited
          </span>
        </div>
        <p className="border-b border-border px-4 py-2 text-xs text-fg-muted">
          The figures the report was written from. A numbered marker shows where the report cites a
          figure; select it to jump to the sentence.
        </p>
        <div className="flex flex-col divide-y divide-border">
          {groups.map((g) => (
            <Group key={g.key} group={g} byField={byField} />
          ))}
        </div>
      </aside>
    </div>
  );
}

function Prose({ pieces, labels }: { pieces: Piece[]; labels: Map<string, string> }) {
  return pieces.map((p, i) =>
    p.kind === "text" ? (
      <span key={i}>{p.text}</span>
    ) : (
      <a
        key={i}
        id={`cite-${p.n}`}
        href={`#${factId(p.field)}`}
        className="cite"
        aria-label={`${p.text}, source ${p.n}: ${labels.get(p.field) ?? p.field}`}
      >
        {p.text}
        <sup aria-hidden="true">{p.n}</sup>
      </a>
    ),
  );
}

function Points({ title, items, labels }: { title: string; items: Piece[][]; labels: Map<string, string> }) {
  return (
    <div className="flex flex-col gap-1.5">
      <h3 className="eyebrow">{title}</h3>
      <ul className="flex list-disc flex-col gap-1.5 pl-5 text-sm leading-relaxed">
        {items.map((pieces, i) => (
          <li key={i}>
            <Prose pieces={pieces} labels={labels} />
          </li>
        ))}
      </ul>
    </div>
  );
}

function Refs({ ns }: { ns: number[] | undefined }) {
  if (!ns?.length) return null;
  return (
    <span className="flex gap-1">
      {ns.map((n) => (
        <a key={n} href={`#cite-${n}`} className="cite-ref" aria-label={`Cited at ${n} in the report`}>
          {n}
        </a>
      ))}
    </span>
  );
}

function Stat({ row, byField }: { row: FactRow; byField: Map<string, number[]> }) {
  return (
    <div id={factId(row.field)} className="fact-target flex flex-col gap-0.5 rounded px-1 py-0.5">
      <dt className="text-2xs text-fg-subtle">{row.label}</dt>
      <dd className="flex items-center gap-1.5">
        <span className="num font-semibold">{row.value}</span>
        <Refs ns={byField.get(row.field)} />
      </dd>
    </div>
  );
}

function Group({ group: g, byField }: { group: FactGroup; byField: Map<string, number[]> }) {
  return (
    <section className="flex flex-col gap-2 px-4 py-3" aria-label={g.title}>
      <h3 className="eyebrow">{g.title}</h3>
      {g.component ? (
        <dl className="grid grid-cols-3 gap-2">
          <Stat row={g.component.score} byField={byField} />
          <Stat row={g.component.weight} byField={byField} />
          <Stat row={g.component.adds} byField={byField} />
        </dl>
      ) : null}
      {g.component?.missing ? (
        <p>
          <span className="tag">No data</span>{" "}
          <span className="text-xs text-fg-muted">{g.component.missing}</span>
        </p>
      ) : null}
      {g.rows.length ? (
        <dl className="flex flex-col">
          {g.rows.map((r) => (
            <div
              key={r.field}
              id={factId(r.field)}
              className="fact-target flex items-baseline justify-between gap-3 rounded px-1 py-1 text-sm"
            >
              <dt className="min-w-0 text-fg-muted">{r.label}</dt>
              <dd className="flex shrink-0 items-center gap-1.5">
                <span className={r.numeric ? "num" : undefined}>{r.value}</span>
                <Refs ns={byField.get(r.field)} />
              </dd>
            </div>
          ))}
        </dl>
      ) : null}
    </section>
  );
}
