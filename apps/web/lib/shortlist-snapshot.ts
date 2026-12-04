import type { ClubTargets, ShortlistSnapshot } from "./types";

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
