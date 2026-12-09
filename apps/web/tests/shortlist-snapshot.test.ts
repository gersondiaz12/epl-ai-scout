import { describe, expect, it } from "vitest";
import { rankNow, snapshotFromTargets } from "@/lib/shortlist-snapshot";
import { candidate, targets } from "./fixtures";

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

describe("rankNow", () => {
  const snap = () => snapshotFromTargets(targets(), 103)!; // saved at #3

  it("is 'same' when the player keeps their rank, with today's numbers", () => {
    const today = targets();
    expect(rankNow(snap(), today)).toEqual({
      status: "same",
      rank: 3,
      score: 0.8,
      // Today's component scores and weights, copied from the response unchanged.
      components: today.candidates[2].components,
      weights: today.weights,
      candidates_total: 41,
      as_of: "2026-12-04",
      config_version: "abc123def456",
    });
  });

  it("is 'changed' with the current rank and score when the rank moved", () => {
    const today = targets([
      candidate(1, 103, "Cal Cool", 0.88),
      candidate(2, 101, "Ann Able", 0.86),
    ]);
    today.as_of = "2026-12-07";
    expect(rankNow(snap(), today)).toMatchObject({
      status: "changed",
      rank: 1,
      score: 0.88,
      as_of: "2026-12-07",
    });
  });

  it("is 'outside' when the response stops before the player but the ranking goes on", () => {
    const today = targets([candidate(1, 101, "Ann Able", 0.9)]); // 1 row of 41
    expect(rankNow(snap(), today)).toMatchObject({ status: "outside", candidates_total: 41 });
  });

  it("is 'unranked' when the full ranking no longer has the player", () => {
    const today = targets([candidate(1, 101, "Ann Able", 0.9)]);
    today.candidates_total = 1;
    expect(rankNow(snap(), today)).toMatchObject({ status: "unranked", candidates_total: 1 });
  });

  it("is 'unavailable' when the ranking can't be read", () => {
    expect(rankNow(snap(), null)).toEqual({ status: "unavailable" });
  });
});
