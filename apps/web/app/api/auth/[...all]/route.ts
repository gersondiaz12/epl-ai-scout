import { toNextJsHandler } from "better-auth/next-js";
import { auth } from "@/lib/auth";

/** Better Auth's endpoints under /api/auth (sign-up, sign-in, sign-out, session, jwks). */
export const { GET, POST } = toNextJsHandler(auth);
