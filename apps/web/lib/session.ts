import "server-only";
import { headers } from "next/headers";
import { notFound, redirect } from "next/navigation";
import { cache } from "react";
import type { Role } from "@/db/auth-schema";
import { auth } from "./auth";

/**
 * The data access layer for auth: every server-side check reads the session
 * row through here. Request-time only, so callers render inside <Suspense>,
 * never inside "use cache".
 */

export type CurrentUser = { id: string; name: string; email: string; role: Role };

/** The signed-in user, or null. Read once per request. */
export const getCurrentUser = cache(async (): Promise<CurrentUser | null> => {
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session) return null;
  const { id, name, email, role } = session.user;
  return { id, name, email, role: role === "operator" ? "operator" : "scout" };
});

/** Only same-site paths are allowed as a post-sign-in destination. */
export function safeNext(next: string | string[] | undefined): string {
  const value = Array.isArray(next) ? next[0] : next;
  return value && value.startsWith("/") && !value.startsWith("//") && !value.startsWith("/\\")
    ? value
    : "/";
}

/** The signed-in user; otherwise redirect to sign-in and come back to `path`. */
export async function requireUser(path: string): Promise<CurrentUser> {
  const user = await getCurrentUser();
  if (!user) redirect(`/sign-in?next=${encodeURIComponent(safeNext(path))}`);
  return user;
}

/**
 * A signed-in operator. Scouts get a 404, so the operator area doesn't
 * advertise itself. Call it in every operator page and server action.
 */
export async function requireOperator(path: string): Promise<CurrentUser> {
  const user = await requireUser(path);
  if (user.role !== "operator") notFound();
  return user;
}
