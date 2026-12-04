import "server-only";
import { headers } from "next/headers";
import { auth } from "./auth";
import type { OperatorStatus } from "./types";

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
