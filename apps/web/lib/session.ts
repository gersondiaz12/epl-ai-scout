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

/** The signed-in account and this session, for the account page. Dates are ISO strings. */
export type Account = {
  user: CurrentUser & { createdAt: string };
  session: { createdAt: string; expiresAt: string };
};

/** The session row and its user, read once per request. */
const readSession = cache(async () => auth.api.getSession({ headers: await headers() }));

function toAccount(session: NonNullable<Awaited<ReturnType<typeof readSession>>>): Account {
  const { id, name, email, role, createdAt } = session.user;
  return {
    user: {
      id,
      name,
      email,
      role: role === "operator" ? "operator" : "scout",
      createdAt: new Date(createdAt).toISOString(),
    },
    session: {
      createdAt: new Date(session.session.createdAt).toISOString(),
      expiresAt: new Date(session.session.expiresAt).toISOString(),
    },
  };
}

/** The signed-in user, or null. */
export async function getCurrentUser(): Promise<CurrentUser | null> {
  const session = await readSession();
  if (!session) return null;
  const { id, name, email, role } = toAccount(session).user;
  return { id, name, email, role };
}

/** Only same-site paths are allowed as a post-sign-in destination. */
export function safeNext(next: string | string[] | undefined): string {
  const value = Array.isArray(next) ? next[0] : next;
  return value && value.startsWith("/") && !value.startsWith("//") && !value.startsWith("/\\")
    ? value
    : "/";
}

function toSignIn(path: string): never {
  redirect(`/sign-in?next=${encodeURIComponent(safeNext(path))}`);
}

/** The signed-in user; otherwise redirect to sign-in and come back to `path`. */
export async function requireUser(path: string): Promise<CurrentUser> {
  const user = await getCurrentUser();
  if (!user) toSignIn(path);
  return user;
}

/** The signed-in account with this session's dates; otherwise redirect to sign-in. */
export async function requireAccount(path: string): Promise<Account> {
  const session = await readSession();
  if (!session) toSignIn(path);
  return toAccount(session);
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
