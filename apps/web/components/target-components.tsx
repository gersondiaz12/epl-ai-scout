import { formatNumber, formatPercent } from "@/lib/format";
import type { Target } from "@/lib/types";

export type ComponentKey = keyof Target["components"];

/** The target ranking's five measures, in display order. */
export const COMPONENT_COLUMNS: { key: ComponentKey; title: string; long: string }[] = [
  { key: "position_fit", title: "Position", long: "Position fit" },
  { key: "performance", title: "Performance", long: "Performance against the club's incumbents" },
  { key: "style", title: "Style", long: "Style similarity to players the club does well with" },
  { key: "age_fit", title: "Age", long: "Age fit" },
  { key: "value_gap", title: "Value", long: "Predicted value against Transfermarkt value" },
];

/**
 * A candidate's five component scores: score, weight, what it adds to the
 * total, and the reason. Every value comes from the API (live, or a stored
 * shortlist snapshot); nothing is computed here.
 */
export function TargetComponents({
  components,
  weights,
}: {
  components: Target["components"];
  weights: Record<string, number>;
}) {
  return (
    <dl className="grid gap-px bg-border sm:grid-cols-2 xl:grid-cols-5">
      {COMPONENT_COLUMNS.map((col) => {
        const c = components[col.key];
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
