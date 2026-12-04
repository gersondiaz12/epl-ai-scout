"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { authClient } from "@/lib/auth-client";

/**
 * Ends this session (the session row is deleted, so the cookie can't be
 * reused) and goes to the home page. Says so while it runs, and if it fails.
 */
export function SignOutButton({ className }: { className: string }) {
  const router = useRouter();
  const [state, setState] = useState<"idle" | "pending" | "failed">("idle");

  async function signOut() {
    setState("pending");
    const { error } = await authClient.signOut().catch(() => ({ error: true }));
    if (error) {
      setState("failed");
      return;
    }
    router.push("/");
    router.refresh();
  }

  return (
    <>
      <button
        type="button"
        className={className}
        onClick={signOut}
        disabled={state === "pending"}
        aria-busy={state === "pending"}
      >
        {state === "pending" ? "Signing out…" : "Sign out"}
      </button>
      {state === "failed" ? (
        <span role="alert" className="field-error">
          Couldn&apos;t sign you out. Try again.
        </span>
      ) : null}
    </>
  );
}
