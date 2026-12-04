"use client";

import { inferAdditionalFields } from "better-auth/client/plugins";
import { createAuthClient } from "better-auth/react";
import type { auth } from "./auth";

/**
 * The browser side of Better Auth: sign-up, sign-in, sign-out and the session
 * for the header. These go through /api/auth, so they're rate limited. Never
 * use this for authorisation; the server checks in lib/session.ts do that.
 */
export const authClient = createAuthClient({
  plugins: [inferAdditionalFields<typeof auth>()],
});
