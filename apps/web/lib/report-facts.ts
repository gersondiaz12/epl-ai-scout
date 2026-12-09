import { COMPONENT_COLUMNS, type ComponentKey } from "@/components/target-components";
import {
  formatDate,
  formatDelta,
  formatMarketValue,
  formatNumber,
  formatPercent,
  MISSING,
} from "./format";
import type { ReportFacts } from "./types";

/**
 * Turns a report's stored facts (exactly what Claude saw) into labelled rows
 * for the sources panel. Values are formatted with lib/format at the
 * precision the API stored them with; nothing is computed here.
 */

export type FactRow = { field: string; label: string; value: string; numeric: boolean };

export type FactGroup = {
  key: string;
  title: string;
  /** For a ranking component: its score, weight and what it adds. */
  component?: {
    key: ComponentKey;
    score: FactRow;
    weight: FactRow;
    adds: FactRow;
    missing: string | null;
  };
  rows: FactRow[];
};

const METRICS: Record<string, string> = {
  xg: "xG",
  xa: "xA",
  goals: "Goals",
  ga: "Goals + assists",
  tackles: "Tackles",
  cbi: "Clearances, blocks and interceptions",
  recoveries: "Recoveries",
  saves: "Saves",
  xg_conceded: "xG conceded",
};

const MISSING_LABELS: Record<string, string> = {
  no_measured_performance: "No measured performance",
  no_measured_incumbent: "No measured incumbent",
  no_successful_player: "No player the club does well with",
  no_style_vector: "No style data for this player",
  no_comparable_style: "No comparable style",
  unknown_age: "Age unknown",
  no_valuation: "No valuation",
};

/** A fact's value as text, by its unit, at its stored precision. */
export function formatFact(facts: ReportFacts, field: string): string {
  const value = facts.values[field];
  const spec = facts.units[field];
  if (typeof value !== "number" || !spec) return value === null || value === undefined ? MISSING : String(value);
  switch (spec.unit) {
    case "rank":
      return `#${formatNumber(value)}`;
    case "eur":
      return formatMarketValue(value);
    case "fraction":
      return formatPercent(value, Math.max(0, spec.places - 2));
    case "percentile_points":
      return formatDelta(value, spec.places);
    default:
      return formatNumber(value, spec.places);
  }
}

export function groupFacts(facts: ReportFacts): FactGroup[] {
  const v = facts.values;
  const used = new Set<string>();
  const row = (field: string, label: string): FactRow | null => {
    if (!(field in v) || v[field] === null) return null;
    used.add(field);
    return { field, label, value: formatFact(facts, field), numeric: field in facts.units };
  };
  const fixed = (field: string, label: string): FactRow => ({
    field,
    label,
    value: formatFact(facts, field),
    numeric: true,
  });
  const rows = (...r: (FactRow | null)[]) => r.filter((x): x is FactRow => x !== null);

  const groups: FactGroup[] = [
    {
      key: "decision",
      title: "Ranking",
      rows: rows(
        row("decision.rank", "Rank"),
        row("decision.candidates_total", "Candidates ranked"),
        row("decision.score", "Score"),
      ),
    },
  ];
  used.add("need.club").add("need.position").add("player.name").add("player.club");

  for (const col of COMPONENT_COLUMNS) {
    const base = `components.${col.key}`;
    // tactical_fit exists only when the API's flag is on: skip a component with no facts at all.
    if (!Object.keys(v).some((k) => k.startsWith(`${base}.`))) continue;
    const missing = v[`${base}.missing`];
    for (const k of ["score", "weight", "contribution", "missing"]) used.add(`${base}.${k}`);
    const extra: (FactRow | null)[] = [];
    if (col.key === "position_fit") {
      extra.push(row(`${base}.main_slot`, "Main position"));
      if (base + ".is_main" in v) {
        used.add(`${base}.is_main`);
        extra.push({
          field: `${base}.is_main`,
          label: "Plays the need's position as main",
          value: v[`${base}.is_main`] ? "Yes" : "No",
          numeric: false,
        });
      }
    } else if (col.key === "performance") {
      extra.push(
        row(`${base}.candidate_percentile`, "Performance percentile"),
        row(`${base}.incumbent_level`, "Club's incumbents"),
        row(`${base}.pool_size`, "Players compared"),
      );
      used.add(`${base}.pool`);
      const metrics = Object.keys(v)
        .filter((f) => f.startsWith(`${base}.metrics.`) && f.endsWith(".per90"))
        .map((f) => f.split(".")[3]);
      for (const m of metrics) {
        const name = METRICS[m] ?? m;
        extra.push(
          row(`${base}.metrics.${m}.per90`, `${name} per 90`),
          row(`${base}.metrics.${m}.percentile`, `${name} percentile`),
        );
      }
    } else if (col.key === "style") {
      const who = v[`${base}.best_match.name`];
      used.add(`${base}.best_match.name`).add(`${base}.best_match.slot`);
      extra.push(row(`${base}.best_match.similarity`, `Similarity to ${who ?? "the closest match"}`));
    } else if (col.key === "age_fit") {
      extra.push(
        row(`${base}.age`, "Age"),
        row(`${base}.ideal_from`, "Ideal age from"),
        row(`${base}.ideal_to`, "Ideal age to"),
      );
    } else if (col.key === "value_gap") {
      const on = v[`${base}.current_valued_on`];
      used.add(`${base}.current_valued_on`);
      extra.push(
        row(`${base}.predicted_value_eur`, "Model estimate"),
        row(`${base}.current_value_eur`, on ? `Transfermarkt value, ${formatDate(String(on))}` : "Transfermarkt value"),
      );
    }
    groups.push({
      key: col.key,
      title: col.long,
      component: {
        key: col.key,
        score: fixed(`${base}.score`, "Score"),
        weight: fixed(`${base}.weight`, "Weight"),
        adds: fixed(`${base}.contribution`, "Adds to the total"),
        missing: typeof missing === "string" ? (MISSING_LABELS[missing] ?? missing) : null,
      },
      rows: rows(...extra),
    });
  }

  groups.push(
    {
      key: "need",
      title: "The need",
      rows: rows(
        row("need.rank", `Need rank at ${v["need.club"] ?? "the club"}`),
        row("need.score", "Need score"),
        row("need.severity", "Severity"),
      ),
    },
    {
      key: "player",
      title: "Player",
      rows: rows(row("player.age", "Age"), row("player.minutes", "League minutes this season")),
    },
  );

  groups.push({
    key: "derived",
    title: "Worked out by the ranking engine",
    rows: rows(
      row("derived.performance_gap", "Percentile gap to the club's incumbents"),
      row("derived.value_gap_pct", "Model estimate against Transfermarkt value"),
    ),
  });

  // Anything the API sent that isn't listed above still shows, so no fact is hidden.
  const rest = Object.keys(v).filter((f) => !used.has(f) && v[f] !== null);
  if (rest.length) {
    groups.push({
      key: "other",
      title: "Other facts",
      rows: rest.map((f) => ({ field: f, label: f, value: formatFact(facts, f), numeric: f in facts.units })),
    });
  }
  return groups.filter((g) => g.component || g.rows.length);
}
