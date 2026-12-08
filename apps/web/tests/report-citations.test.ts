import { describe, expect, it } from "vitest";
import { citationsByField, citeReport, factId } from "@/lib/report-citations";
import { formatFact, groupFacts } from "@/lib/report-facts";
import type { ReportDraft, ReportFacts } from "@/lib/types";

const claim = (field: string, text: string, value: number, quote: string) => ({ field, text, value, quote });

const DRAFT: ReportDraft = {
  headline: "Diogo Dalot ranks #1 of 49 for the right-back need.",
  summary: "His performance sits in the 63rd percentile with 0.21 xA per 90, valued at €28.0m.",
  strengths: ["Performance carries a 30% weight."],
  concerns: ["Ranks #1 but only just."],
  claims: [
    claim("decision.rank", "#1", 1, "ranks #1 of 49"),
    claim("decision.candidates_total", "49", 49, "#1 of 49"),
    claim("components.performance.candidate_percentile", "63rd", 63, "in the 63rd percentile"),
    claim("components.performance.metrics.xa.per90", "0.21", 0.21, "with 0.21 xA per 90"),
    claim("components.value_gap.predicted_value_eur", "€28.0m", 28e6, "valued at €28.0m"),
    claim("components.performance.weight", "30%", 0.3, "carries a 30% weight"),
    claim("decision.rank", "#1", 1, "Ranks #1 but"),
  ],
};

describe("citeReport", () => {
  it("links every number to its claim, numbered in reading order, prose unchanged", () => {
    const r = citeReport(DRAFT);
    expect(r.citations.map((c) => [c.n, c.text, c.field])).toEqual([
      [1, "#1", "decision.rank"],
      [2, "49", "decision.candidates_total"],
      [3, "63rd", "components.performance.candidate_percentile"],
      [4, "0.21", "components.performance.metrics.xa.per90"],
      [5, "€28.0m", "components.value_gap.predicted_value_eur"],
      [6, "30%", "components.performance.weight"],
      [7, "#1", "decision.rank"],
    ]);
    const text = (pieces: { text: string }[]) => pieces.map((p) => p.text).join("");
    expect(text(r.headline)).toBe(DRAFT.headline);
    expect(text(r.summary)).toBe(DRAFT.summary);
    // "per 90" is a unit, not a cited number.
    expect(r.summary.filter((p) => p.kind === "cite").map((p) => p.text)).toEqual([
      "63rd",
      "0.21",
      "€28.0m",
    ]);
  });

  it("groups citation numbers by field and gives each field a stable id", () => {
    const by = citationsByField(citeReport(DRAFT).citations);
    expect(by.get("decision.rank")).toEqual([1, 7]);
    expect(factId("components.performance.metrics.xa.per90")).toBe(
      "fact-components-performance-metrics-xa-per90",
    );
  });

  it("leaves a number with no claim as plain text", () => {
    const r = citeReport({ ...DRAFT, headline: "Rated 9 by nobody.", claims: [] });
    expect(r.headline).toEqual([{ kind: "text", text: "Rated 9 by nobody." }]);
  });
});

const FACTS: ReportFacts = {
  v: 1,
  season: "2026-27",
  config_version: "abc123def456",
  style_build_id: 3,
  valuation_model_version: "with_prev-x",
  values: {
    "player.name": "Diogo Dalot",
    "need.club": "Bournemouth",
    "decision.rank": 1,
    "decision.score": 0.89,
    "components.performance.score": 0.96,
    "components.performance.weight": 0.3,
    "components.performance.contribution": 0.29,
    "components.performance.missing": null,
    "components.performance.candidate_percentile": 63,
    "components.style.missing": "no_successful_player",
    "components.value_gap.predicted_value_eur": 28_000_000,
    "components.value_gap.current_valued_on": "2026-06-03",
    "derived.performance_gap": -4.5,
    "derived.value_gap_pct": -0.07,
  },
  units: {
    "decision.rank": { unit: "rank", places: 0 },
    "decision.score": { unit: "score", places: 2 },
    "components.performance.score": { unit: "score", places: 2 },
    "components.performance.weight": { unit: "fraction", places: 2 },
    "components.performance.contribution": { unit: "score", places: 2 },
    "components.performance.candidate_percentile": { unit: "percentile", places: 1 },
    "components.value_gap.predicted_value_eur": { unit: "eur", places: 0 },
    "derived.performance_gap": { unit: "percentile_points", places: 1 },
    "derived.value_gap_pct": { unit: "fraction", places: 2 },
  },
};

describe("report facts", () => {
  it("formats each fact by its unit at its stored precision", () => {
    expect(formatFact(FACTS, "decision.rank")).toBe("#1");
    expect(formatFact(FACTS, "decision.score")).toBe("0.89");
    expect(formatFact(FACTS, "components.performance.weight")).toBe("30%");
    expect(formatFact(FACTS, "components.performance.candidate_percentile")).toBe("63.0");
    expect(formatFact(FACTS, "components.value_gap.predicted_value_eur")).toBe("€28.0m");
    expect(formatFact(FACTS, "derived.performance_gap")).toBe("−4.5");
    expect(formatFact(FACTS, "derived.value_gap_pct")).toBe("−7%");
  });

  it("groups facts under the ranking components and shows missing data", () => {
    const groups = groupFacts(FACTS);
    const perf = groups.find((g) => g.key === "performance")!;
    expect(perf.component?.score.value).toBe("0.96");
    expect(perf.component?.weight.value).toBe("30%");
    expect(perf.rows.map((r) => r.field)).toEqual(["components.performance.candidate_percentile"]);
    expect(groups.find((g) => g.key === "style")?.component?.missing).toBe(
      "No player the club does well with",
    );
    const value = groups.find((g) => g.key === "value_gap")!;
    expect(value.rows[0].label).toBe("Model estimate");
  });
});
