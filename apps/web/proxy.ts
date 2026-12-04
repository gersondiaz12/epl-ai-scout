import { getSessionCookie } from "better-auth/cookies";
import { type NextRequest, NextResponse } from "next/server";

/**
 * A fast, optimistic bounce to sign-in for protected areas when there's no
 * session cookie at all. It is NOT the security check: it doesn't validate
 * the cookie. Every protected page and server action checks the session
 * itself (lib/session.ts), and FastAPI verifies its own JWT.
 */
export function proxy(request: NextRequest) {
  if (getSessionCookie(request)) return NextResponse.next();
  const url = new URL("/sign-in", request.url);
  url.searchParams.set("next", request.nextUrl.pathname + request.nextUrl.search);
  return NextResponse.redirect(url);
}

export const config = {
  matcher: ["/account/:path*", "/shortlists/:path*", "/reports/:path*", "/operator/:path*"],
};
