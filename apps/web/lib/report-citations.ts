import type { ReportClaim, ReportDraft } from "./types";

/**
 * Pairs each number written in a validated report with the claim that cites
 * it, so the page can link the number to its source fact. Pure string
 * matching: the API's validator has already checked that every number in the
 * prose has exactly one claim with the same text, and that the claim's value
 * matches the fact. Nothing here computes or reformats a number; the prose is
 * shown exactly as returned.
 *
 * Citations are numbered in reading order: headline, summary, strengths,
 * concerns.
 */

export type Piece =
  | { kind: "text"; text: string }
  | { kind: "cite"; text: string; n: number; field: string };

export type Citation = { n: number; field: string; text: string };

export type CitedReport = {
  headline: Piece[];
  summary: Piece[];
  strengths: Piece[][];
  concerns: Piece[][];
  citations: Citation[];
};

// The same shapes app/reports/validate.py reads: #3, €28.0m, 30%, 63rd, +45.0.
const NUMBER =
  /(?<![\w.,#€])[+\-−–]?#?€?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:\s?(?:bn|m|k)(?![A-Za-z]))?(?:%|st|nd|rd|th)?(?!\w)/gu;
const PER_90 = /\bper[\s-]?90\b|\bp90\b/gi; // a unit, not a number

export function normalise(text: string): string {
  return text.replace(/\s+/g, "").replace(/[−–]/g, "-").toLowerCase();
}

export function citeReport(draft: ReportDraft): CitedReport {
  const unused = draft.claims.map((c, i) => ({ claim: c, i }));
  const citations: Citation[] = [];

  function take(text: string, segment: string): ReportClaim | null {
    const key = normalise(text);
    const same = unused.filter((u) => normalise(u.claim.text) === key);
    if (!same.length) return null;
    // Prefer the claim whose quote is in this sentence.
    const pick = same.find((u) => segment.includes(u.claim.quote)) ?? same[0];
    unused.splice(unused.indexOf(pick), 1);
    return pick.claim;
  }

  function pieces(segment: string): Piece[] {
    const out: Piece[] = [];
    // Mask "per 90" so its digits aren't read as a number.
    const scan = segment.replace(PER_90, (m) => " ".repeat(m.length));
    let at = 0;
    for (const m of scan.matchAll(NUMBER)) {
      const start = m.index;
      const text = segment.slice(start, start + m[0].length);
      const claim = take(text, segment);
      if (!claim) continue;
      if (start > at) out.push({ kind: "text", text: segment.slice(at, start) });
      const n = citations.length + 1;
      citations.push({ n, field: claim.field, text });
      out.push({ kind: "cite", text, n, field: claim.field });
      at = start + text.length;
    }
    if (at < segment.length) out.push({ kind: "text", text: segment.slice(at) });
    return out;
  }

  return {
    headline: pieces(draft.headline),
    summary: pieces(draft.summary),
    strengths: draft.strengths.map(pieces),
    concerns: draft.concerns.map(pieces),
    citations,
  };
}

/** The citation numbers pointing at each field, for the sources list. */
export function citationsByField(citations: Citation[]): Map<string, number[]> {
  const map = new Map<string, number[]>();
  for (const c of citations) map.set(c.field, [...(map.get(c.field) ?? []), c.n]);
  return map;
}

/** A stable element id for a fact's row. */
export function factId(field: string): string {
  return `fact-${field.replace(/[^a-z0-9]+/gi, "-")}`;
}
