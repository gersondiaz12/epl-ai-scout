import type { ClubTargets, Target, TargetComponent } from "@/lib/types";

const component = (score: number, weight: number, reason: string): TargetComponent => ({
  score,
  weight,
  contribution: Math.round(weight * score * 1e6) / 1e6,
  missing: null,
  reason,
  raw: { example: score },
});

export function candidate(rank: number, playerId: number, name: string, score: number): Target {
  return {
    rank,
    player_id: playerId,
    name,
    club: { slug: "albion", name: "Albion" },
    age: 24,
    minutes: 900,
    score,
    ranking_note: rank === 1 ? "0.050 ahead of #2." : `0.050 behind #${rank - 1}.`,
    components: {
      position_fit: component(1, 0.2, "Main position is right-back."),
      performance: component(0.8, 0.3, "70th percentile per 90."),
      style: component(0.75, 0.2, "Closest in style to X."),
      age_fit: component(1, 0.15, "Age 24: inside the 22–27 range."),
      value_gap: component(0.5, 0.15, "Model estimate in line."),
    },
  };
}

/** A ranking for Thinfold's RB need, as GET /clubs/thinfold/needs/RB/targets returns it. */
export function targets(candidates: Target[] = [
  candidate(1, 101, "Ann Able", 0.9),
  candidate(2, 102, "Ben Bold", 0.85),
  candidate(3, 103, "Cal Cool", 0.8),
]): ClubTargets {
  return {
    club: { slug: "thinfold", name: "Thinfold" },
    slot: "RB",
    label: "Right-back",
    as_of: "2026-12-04",
    season: "2026-27",
    config_version: "abc123def456",
    weights: { position_fit: 0.2, performance: 0.3, style: 0.2, age_fit: 0.15, value_gap: 0.15 },
    need: { rank: 1, score: 0.61, severity: "high" },
    inputs: {},
    incumbent_level: 40,
    successful_players: { basis: "none", players: [] },
    excluded: {},
    candidates_total: 41,
    candidates,
    archetypes: { fit_id: null, players: {}, missing: {} },
  };
}
