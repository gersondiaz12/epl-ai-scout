"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef } from "react";
import { authClient } from "@/lib/auth-client";

/**
 * Sign in, or the signed-in user's menu with sign-out. Reads the session in
 * the browser so every page (including the error page) can show it without
 * delaying the server render. Display only: what a user may see is decided
 * on the server (lib/session.ts) and by FastAPI.
 */
export function UserMenu() {
  const { data, isPending } = authClient.useSession();
  const router = useRouter();
  const ref = useRef<HTMLDetailsElement>(null);

  // Same close-on-outside-click and Escape handling as the nav menu.
  useEffect(() => {
    const details = ref.current;
    if (!details) return;
    const onPointerDown = (e: PointerEvent) => {
      if (details.open && !details.contains(e.target as Node)) details.open = false;
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && details.open) {
        details.open = false;
        details.querySelector("summary")?.focus();
      }
    };
    document.addEventListener("pointerdown", onPointerDown);
    details.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      details.removeEventListener("keydown", onKeyDown);
    };
  }, [data]);

  if (isPending) return <span className="inline-block w-16" aria-hidden="true" />;

  if (!data) {
    return (
      <Link href="/sign-in" className="btn btn-ghost btn-sm whitespace-nowrap">
        Sign in
      </Link>
    );
  }

  const { user } = data;
  async function signOut() {
    await authClient.signOut();
    router.push("/");
    router.refresh();
  }

  return (
    <details ref={ref} className="menu">
      <summary className="btn btn-ghost btn-sm max-w-40">
        <span className="truncate">{user.name}</span>
        <span aria-hidden="true" className="text-fg-subtle">
          ▾
        </span>
      </summary>
      <div className="menu__panel w-56">
        <div className="flex flex-col gap-0.5 border-b border-border px-3 py-2">
          <span className="truncate text-sm font-medium">{user.name}</span>
          <span className="truncate text-xs text-fg-muted">{user.email}</span>
          <span className="text-xs text-fg-subtle">
            {user.role === "operator" ? "Operator" : "Scout"}
          </span>
        </div>
        <ul>
          {user.role === "operator" ? (
            <li>
              <Link href="/operator" className="menu__item">
                Operator
              </Link>
            </li>
          ) : null}
          <li>
            <button type="button" className="menu__item w-full text-left" onClick={signOut}>
              Sign out
            </button>
          </li>
        </ul>
      </div>
    </details>
  );
}
