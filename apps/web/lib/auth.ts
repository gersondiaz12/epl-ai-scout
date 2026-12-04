import "server-only";
import { betterAuth } from "better-auth";
import { drizzleAdapter } from "better-auth/adapters/drizzle";
import { nextCookies } from "better-auth/next-js";
import { jwt } from "better-auth/plugins/jwt";
import { db } from "@/db";
import { schema } from "@/db/auth-schema";

/**
 * Better Auth: email + password accounts, database sessions, and short-lived
 * JWTs for calling FastAPI. Nothing else (no social login, reset, 2FA or
 * email verification yet).
 *
 * Env (apps/web/.env.local): BETTER_AUTH_SECRET, BETTER_AUTH_URL,
 * AUTH_DATABASE_URL.
 */

/** Must match apps/api settings.auth_jwt_audience. */
export const API_AUDIENCE = "epl-ai-scout-api";
/** How long a JWT for FastAPI lives. Minted per request, so this only bounds replay. */
export const API_TOKEN_LIFETIME = "5m";

const BASE_URL = process.env.BETTER_AUTH_URL ?? "http://localhost:3000";

export const auth = betterAuth({
  appName: "EPL AI Scout",
  baseURL: BASE_URL,
  database: drizzleAdapter(db, { provider: "pg", schema }),
  emailAndPassword: {
    enabled: true,
    minPasswordLength: 12,
    maxPasswordLength: 128,
    autoSignIn: true, // signed in straight after sign-up
  },
  user: {
    additionalFields: {
      // Every account starts as a scout; the client can never set this.
      role: { type: "string", required: false, defaultValue: "scout", input: false },
    },
  },
  session: {
    expiresIn: 60 * 60 * 24 * 7, // 7 days
    updateAge: 60 * 60 * 24, // slides forward at most once a day
    // No cookie cache: every check reads the session row, so sign-out and
    // role changes take effect on the next request.
    cookieCache: { enabled: false },
  },
  rateLimit: {
    enabled: true,
    storage: "database",
    window: 60,
    max: 100,
    customRules: {
      "/sign-in/email": { window: 60, max: 5 },
      "/sign-up/email": { window: 60, max: 3 },
    },
  },
  // The JWT for FastAPI is minted server-side only (lib/api-auth.ts): the
  // browser-facing /token endpoint is off, and so is the set-auth-jwt header.
  disabledPaths: ["/token"],
  advanced: {
    useSecureCookies: process.env.NODE_ENV === "production",
  },
  plugins: [
    jwt({
      disableSettingJwtHeader: true,
      jwks: { keyPairConfig: { alg: "EdDSA", crv: "Ed25519" } },
      jwt: {
        issuer: BASE_URL,
        audience: API_AUDIENCE,
        expirationTime: API_TOKEN_LIFETIME,
        // Only what FastAPI needs to authorise; `sub` is the user id.
        definePayload: ({ user }) => ({ role: user.role === "operator" ? "operator" : "scout" }),
      },
    }),
    nextCookies(), // keep last: lets server actions set auth cookies
  ],
});

export type Session = typeof auth.$Infer.Session;
