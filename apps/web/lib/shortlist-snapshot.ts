import type { ClubTargets, ShortlistSnapshot, Target } from "./types";

/**
 * The snapshot stored when a player is added to a shortlist from a squad
 * need: that player's row of the target ranking, copied field by field from
 * the API response, with nothing computed here. null when the player isn't in
 * the ranking, in which case they can't be added "from" that need.
 */
export function snapshotFromTargets(
  targets: ClubTargets,
  playerId: number,
): ShortlistSnapshot | null {
  const c = targets.candidates.find((candidate) => candidate.player_id === playerId);
  if (!c) return null;
  return {
    v: 1,
    as_of: targets.as_of,
    season: targets.season,
    config_version: targets.config_version,
    club: targets.club,
    slot: targets.slot,
    label: targets.label,
    need: targets.need,
    player: { player_id: c.player_id, name: c.name, club: c.club, age: c.age, minutes: c.minutes },
    rank: c.rank,
    candidates_total: targets.candidates_total,
    score: c.score,
    ranking_note: c.ranking_note,
    weights: targets.weights,
    components: c.components,
  };
}

/** How deep the current ranking is read when comparing with a snapshot. */
export const CURRENT_RANK_LIMIT = 100;

export type RankNow =
  /** The ranking couldn't be read (API down, club or need gone). */
  | { status: "unavailable" }
  /** Ranked today: rank, score and component scores as the API returns them. */
  | {
      status: "same" | "changed";
      rank: number;
      score: number;
      components: Target["components"];
      weights: Record<string, number>;
      candidates_total: number;
      as_of: string;
      config_version: string;
    }
  /** Not in the first CURRENT_RANK_LIMIT rows, but the ranking has more. */
  | { status: "outside"; candidates_total: number; as_of: string; config_version: string }
  /** Not ranked for this need at all today. */
  | { status: "unranked"; candidates_total: number; as_of: string; config_version: string };

/**
 * Where a shortlisted player stands in today's ranking for the need they were
 * added from, next to the snapshot. Only compares: every number it returns is
 * copied from `current` (the API response), never derived.
 */
export function rankNow(snapshot: ShortlistSnapshot, current: ClubTargets | null): RankNow {
  if (!current) return { status: "unavailable" };
  const run = {
    candidates_total: current.candidates_total,
    as_of: current.as_of,
    config_version: current.config_version,
  };
  const c = current.candidates.find((candidate) => candidate.player_id === snapshot.player.player_id);
  if (c) {
    return {
      status: c.rank === snapshot.rank ? "same" : "changed",
      rank: c.rank,
      score: c.score,
      components: c.components,
      weights: current.weights,
      ...run,
    };
  }
  // Absent: either the response was cut off before them, or they aren't ranked.
  return { status: current.candidates.length < current.candidates_total ? "outside" : "unranked", ...run };
}
