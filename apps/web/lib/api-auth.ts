import "server-only";
import { headers } from "next/headers";
import { auth } from "./auth";
import type {
  Archetypes,
  ArchetypeName,
  MatchDecision,
  OperatorStatus,
  ReportHistory,
  SavedReport,
  ScoutingReport,
  StoredReport,
  UnmatchedQueue,
} from "./types";

/**
 * Calls to FastAPI's protected routes, as the signed-in user. Each request
 * mints a fresh JWT (EdDSA, 5 minutes, claims sub + role) from the live
 * session, server-side; the token never reaches the browser. Never cached:
 * the answer depends on who's asking. Public football reads stay in lib/api.ts.
 */

const API_URL = process.env.API_URL ?? "http://localhost:8000";

export class ApiAuthError extends Error {
  constructor(public status: number, path: string) {
    super(`API ${status} for ${path}`);
  }
}

async function apiToken(): Promise<string> {
  // Throws (401) when there's no session.
  const { token } = await auth.api.getToken({ headers: await headers() });
  return token;
}

async function authGet<T>(path: string): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    headers: { accept: "application/json", authorization: `Bearer ${await apiToken()}` },
    cache: "no-store",
  });
  if (!response.ok) throw new ApiAuthError(response.status, path);
  return (await response.json()) as T;
}

/** Operators only (FastAPI answers 403 otherwise). */
export function getOperatorStatus(): Promise<OperatorStatus> {
  return authGet<OperatorStatus>("/operator/status");
}

export type ReportSubject = { playerId: number; clubSlug: string; slot: string };

/** The validated report for this player and need, if one exists. Never generates one. */
export function lookupReport({ playerId, clubSlug, slot }: ReportSubject): Promise<ScoutingReport> {
  const q = new URLSearchParams({ player_id: String(playerId), club_slug: clubSlug, slot });
  return authGet<ScoutingReport>(`/reports/lookup?${q}`);
}

/** The signed-in scout's own report generations, newest first. */
export function getMyReports(): Promise<ReportHistory> {
  return authGet<ReportHistory>("/reports/mine");
}

/** The newest checked report per player and need among the signed-in scout's own. */
export async function getMySavedReports(): Promise<SavedReport[]> {
  return (await authGet<{ items: SavedReport[] }>("/reports/mine/saved")).items;
}

/** One of the signed-in scout's own validated reports; 404 for anyone else's. */
export function getMyReport(id: number): Promise<StoredReport> {
  return authGet<StoredReport>(`/reports/${id}`);
}

export type CreateReportResult =
  | { ok: true; report: ScoutingReport }
  | { ok: false; status: number; retryAfter: number | null };

/**
 * Ask FastAPI for the report: the cached one, or a new one written by Claude
 * and checked by the grounding validator (can take a minute). Only ids go in;
 * FastAPI builds the input from its own ranking.
 */
export async function createReport({
  playerId,
  clubSlug,
  slot,
}: ReportSubject): Promise<CreateReportResult> {
  const response = await fetch(`${API_URL}/reports`, {
    method: "POST",
    headers: {
      accept: "application/json",
      "content-type": "application/json",
      authorization: `Bearer ${await apiToken()}`,
    },
    body: JSON.stringify({ player_id: playerId, club_slug: clubSlug, slot }),
    cache: "no-store",
  });
  if (!response.ok) {
    const retry = Number(response.headers.get("retry-after"));
    return { ok: false, status: response.status, retryAfter: Number.isFinite(retry) && retry > 0 ? retry : null };
  }
  return { ok: true, report: (await response.json()) as ScoutingReport };
}

// ---------- Operator: identity review queue (FastAPI checks the operator role) ----------

/** Open unmatched records, newest first, optionally for one source. */
export function getUnmatchedQueue(source?: string): Promise<UnmatchedQueue> {
  const q = source ? `?${new URLSearchParams({ source })}` : "";
  return authGet<UnmatchedQueue>(`/operator/unmatched${q}`);
}

/** Match decisions, newest first, superseded ones included. */
export async function getMatchDecisions(source?: string): Promise<MatchDecision[]> {
  const q = source ? `?${new URLSearchParams({ source })}` : "";
  return (await authGet<{ items: MatchDecision[] }>(`/operator/match-decisions${q}`)).items;
}

export type ResolveAction = "link" | "reject-candidates" | "out-of-scope";

export type ResolveResult =
  | { ok: true; decisions: MatchDecision[] }
  | { ok: false; status: number; detail: string | null };

/**
 * Record an operator's decision on one unmatched record. Only the record id,
 * a candidate key and a reason are sent; FastAPI reads the ids it writes
 * from the stored record and checks the key is one of its candidates.
 */
export async function resolveUnmatched(
  recordId: number,
  action: ResolveAction,
  body: { reason: string; candidate_key?: string },
): Promise<ResolveResult> {
  const response = await fetch(`${API_URL}/operator/unmatched/${recordId}/${action}`, {
    method: "POST",
    headers: {
      accept: "application/json",
      "content-type": "application/json",
      authorization: `Bearer ${await apiToken()}`,
    },
    body: JSON.stringify(body),
    cache: "no-store",
  });
  if (!response.ok) {
    const json = await response.json().catch(() => null);
    const detail = typeof json?.detail === "string" ? json.detail : null;
    return { ok: false, status: response.status, detail };
  }
  return { ok: true, decisions: ((await response.json()) as { items: MatchDecision[] }).items };
}

// ---------- Operator: playstyle archetypes (FastAPI checks the operator role) ----------

/** The active archetype fit (else the newest) with its archetypes and operator names. */
export function getArchetypes(): Promise<Archetypes> {
  return authGet<Archetypes>("/operator/archetypes");
}

export type RenameResult =
  | { ok: true; name: ArchetypeName }
  | { ok: false; status: number; detail: string | null };

/** Add an operator name for one archetype lineage (append-only; the newest wins). */
export async function renameArchetype(
  lineageId: number,
  body: { name: string; reason: string },
): Promise<RenameResult> {
  const response = await fetch(`${API_URL}/operator/archetypes/${lineageId}/names`, {
    method: "POST",
    headers: {
      accept: "application/json",
      "content-type": "application/json",
      authorization: `Bearer ${await apiToken()}`,
    },
    body: JSON.stringify(body),
    cache: "no-store",
  });
  if (!response.ok) {
    const json = await response.json().catch(() => null);
    const detail = typeof json?.detail === "string" ? json.detail : null;
    return { ok: false, status: response.status, detail };
  }
  return { ok: true, name: (await response.json()) as ArchetypeName };
}
