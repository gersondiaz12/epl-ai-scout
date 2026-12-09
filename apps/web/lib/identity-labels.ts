/**
 * Plain-language labels for the matcher's codes (app/identity), for the
 * operator review queue. An unknown code is shown as it is.
 */

export const SIDE_LABELS: Record<string, string> = {
  source_record: "Source record with no player of ours",
  our_player: "Our player with no source record",
};

export const REASON_LABELS: Record<string, string> = {
  no_name_match: "No candidate's name was close enough",
  not_in_source: "Not found in the source",
  source_record_not_ours: "In the source's Premier League squads, but not one of our players",
  no_birth_date: "No birth date to compare",
  conflict_with_existing_link: "Linked automatically, but the birth dates differ",
  ambiguous: "More than one possible match",
  below_threshold: "Best name match is below the threshold",
  one_word_name: "One-word name: too risky to match on",
  code_not_ours: "FPL code that isn't one of our players",
};

export const FAILED_ON_LABELS: Record<string, string> = {
  different_birth_date: "different birth date",
  no_name_match: "names don't match",
  below_threshold: "name match below threshold",
  one_word_name: "one-word name",
  no_birth_date: "no birth date",
};

export const DECISION_LABELS: Record<string, string> = {
  link: "Confirmed match",
  reject: "Rejected candidate",
  no_match: "Out of scope",
};

/** What "out of scope" means for each side. */
export const OUT_OF_SCOPE_LABELS: Record<string, string> = {
  source_record: "Not one of our Premier League players",
  our_player: "Has no record in this source",
};

export const label = (map: Record<string, string>, code: string | null | undefined) =>
  code ? (map[code] ?? code) : null;
