import { formatNumber, formatPercent } from "@/lib/format";
import type { Target } from "@/lib/types";

export type ComponentKey = keyof Target["components"];

/**
 * The target ranking's measures, in display order. tactical_fit exists only
 * when the API's flag is on, so show the columns the response weights.
 */
export const COMPONENT_COLUMNS: { key: ComponentKey; title: string; long: string }[] = [
  { key: "position_fit", title: "Position", long: "Position fit" },
  { key: "performance", title: "Performance", long: "Performance against the club's incumbents" },
  { key: "style", title: "Style", long: "Style similarity to players the club does well with" },
  {
    key: "tactical_fit",
    title: "Tactical fit",
    long: "Playstyle archetype shared with players the club does well with",
  },
  { key: "age_fit", title: "Age", long: "Age fit" },
  { key: "value_gap", title: "Value", long: "Predicted value against Transfermarkt value" },
];

/**
 * A candidate's five component scores: score, weight, what it adds to the
 * total, and the reason. Every value comes from the API (live, or a stored
 * shortlist snapshot); nothing is computed here.
 */
/** The columns a response (or snapshot) actually weights. */
export function columnsFor(weights: Record<string, number>) {
  return COMPONENT_COLUMNS.filter((col) => col.key in weights);
}

export function TargetComponents({
  components,
  weights,
}: {
  components: Target["components"];
  weights: Record<string, number>;
}) {
  return (
    <dl
      className={`grid gap-px bg-border sm:grid-cols-2 ${
        columnsFor(weights).length > 5 ? "xl:grid-cols-3" : "xl:grid-cols-5"
      }`}
    >
      {columnsFor(weights).map((col) => {
        const c = components[col.key];
        if (!c) return null;
        return (
          <div
            key={col.key}
            className="flex flex-col gap-1.5 bg-surface p-3 sm:last:col-span-2 xl:last:col-span-1"
          >
            <dt className="flex items-baseline justify-between gap-2">
              <span className="eyebrow">{col.title}</span>
              <span className="text-2xs text-fg-subtle">
                weight {formatPercent(weights[col.key], 0)}
              </span>
            </dt>
            <dd className="flex items-baseline justify-between gap-2">
              <span className="num text-base font-semibold">
                {formatNumber(c.score, 2)}
                {c.missing ? (
                  <span className="tag ml-2 font-normal" title={c.missing}>
                    No data
                  </span>
                ) : null}
              </span>
              <span className="text-xs text-fg-muted">
                adds <span className="num text-fg">{formatNumber(c.contribution, 3)}</span>
              </span>
            </dd>
            <dd className="text-xs leading-relaxed text-fg-muted">{c.reason}</dd>
          </div>
        );
      })}
    </dl>
  );
}

type Scores = { components: Target["components"]; weights: Record<string, number> };

/**
 * The five component scores when a player was shortlisted beside today's,
 * one row per measure. Both sides are API values (the stored snapshot and
 * today's ranking response), formatted only; nothing is subtracted or derived.
 * `today` is null when today's ranking has no row for the player.
 */
export function ComponentComparison({
  added,
  today,
  todayMissing,
}: {
  added: Scores;
  today: Scores | null;
  todayMissing: string;
}) {
  return (
    <div className="table-scroll">
      <table className="data-table">
        <caption className="sr-only">
          Component scores when added and today, with each measure&apos;s weight
        </caption>
        <thead>
          <tr>
            <th scope="col">Measure</th>
            <th scope="col" className="num">
              When added
            </th>
            <th scope="col" className="num">
              Today
            </th>
          </tr>
        </thead>
        <tbody>
          {COMPONENT_COLUMNS.filter(
            (col) => col.key in added.weights || (today !== null && col.key in today.weights),
          ).map((col) => (
            <tr key={col.key}>
              <th scope="row" className="font-normal">
                {col.title}
              </th>
              <td className="num">
                <ScoreCell scores={added} k={col.key} />
              </td>
              <td className="num">
                {today ? (
                  <ScoreCell scores={today} k={col.key} />
                ) : (
                  <span className="text-xs text-fg-muted">{todayMissing}</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ScoreCell({ scores, k }: { scores: Scores; k: ComponentKey }) {
  const c = scores.components[k];
  if (!c) return <span className="text-xs text-fg-muted">Not in this version</span>;
  return (
    <span className="inline-flex flex-wrap items-baseline justify-end gap-x-2">
      {c.missing ? (
        <span className="tag font-normal" title={c.missing}>
          No data
        </span>
      ) : null}
      <span className="font-semibold">{formatNumber(c.score, 2)}</span>
      <span className="text-2xs text-fg-subtle">weight {formatPercent(scores.weights[k], 0)}</span>
    </span>
  );
}
