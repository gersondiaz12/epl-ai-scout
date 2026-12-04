import { describe, expect, it } from "vitest";
import { snapshotFromTargets } from "@/lib/shortlist-snapshot";
import { targets } from "./fixtures";

describe("snapshotFromTargets", () => {
  it("copies the player's ranking row and the run's identity unchanged", () => {
    const t = targets();
    const row = t.candidates[2];
    const s = snapshotFromTargets(t, 103);
    expect(s).toEqual({
      v: 1,
      as_of: "2026-12-04",
      season: "2026-27",
      config_version: "abc123def456",
      club: { slug: "thinfold", name: "Thinfold" },
      slot: "RB",
      label: "Right-back",
      need: { rank: 1, score: 0.61, severity: "high" },
      player: { player_id: 103, name: "Cal Cool", club: row.club, age: 24, minutes: 900 },
      rank: 3,
      candidates_total: 41,
      score: 0.8,
      ranking_note: row.ranking_note,
      weights: t.weights,
      components: row.components,
    });
    // Every component keeps its score, weight, contribution, reason and raw numbers.
    expect(s?.components.performance).toEqual(row.components.performance);
  });

  it("returns null for a player who isn't in the ranking", () => {
    expect(snapshotFromTargets(targets(), 999)).toBeNull();
  });
});
