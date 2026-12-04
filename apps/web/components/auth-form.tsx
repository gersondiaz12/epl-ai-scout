"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { authClient } from "@/lib/auth-client";

type Mode = "sign-in" | "sign-up";

/** Better Auth error codes → what we tell the user. Sign-in never says whether the email exists. */
function message(mode: Mode, error: { status: number; code?: string }): string {
  if (error.status === 429) return "Too many attempts. Wait a minute, then try again.";
  switch (error.code) {
    case "INVALID_EMAIL_OR_PASSWORD":
      return "That email and password don't match an account.";
    case "USER_ALREADY_EXISTS":
    case "USER_ALREADY_EXISTS_USE_ANOTHER_EMAIL":
      return "There's already an account with this email. Sign in instead.";
    case "PASSWORD_TOO_SHORT":
      return "Use at least 12 characters for your password.";
    case "PASSWORD_TOO_LONG":
      return "Use at most 128 characters for your password.";
    case "INVALID_EMAIL":
      return "Enter a valid email address.";
    default:
      return mode === "sign-in"
        ? "Couldn't sign you in. Try again."
        : "Couldn't create your account. Try again.";
  }
}

/** Email + password sign-in or sign-up. On success, goes to `next` (already checked same-site). */
export function AuthForm({ mode, next }: { mode: Mode; next: string }) {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const email = String(form.get("email") ?? "");
    const password = String(form.get("password") ?? "");
    setPending(true);
    setError(null);
    const { error } =
      mode === "sign-in"
        ? await authClient.signIn.email({ email, password })
        : await authClient.signUp.email({ email, password, name: String(form.get("name") ?? "") });
    if (error) {
      setError(message(mode, error));
      setPending(false);
      return;
    }
    router.replace(next);
    router.refresh();
  }

  const id = (field: string) => `${mode}-${field}`;
  const other = `?next=${encodeURIComponent(next)}`;

  return (
    <form onSubmit={onSubmit} className="panel flex flex-col gap-4 p-4 sm:p-6">
      {mode === "sign-up" ? (
        <div className="flex flex-col gap-1.5">
          <label htmlFor={id("name")} className="text-xs text-fg-muted">
            Name
          </label>
          <input
            id={id("name")}
            name="name"
            className="input"
            required
            maxLength={100}
            autoComplete="name"
          />
        </div>
      ) : null}
      <div className="flex flex-col gap-1.5">
        <label htmlFor={id("email")} className="text-xs text-fg-muted">
          Email
        </label>
        <input
          id={id("email")}
          name="email"
          type="email"
          className="input"
          required
          autoComplete="email"
          spellCheck={false}
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <label htmlFor={id("password")} className="text-xs text-fg-muted">
          Password
        </label>
        <input
          id={id("password")}
          name="password"
          type="password"
          className="input"
          required
          minLength={mode === "sign-up" ? 12 : undefined}
          maxLength={128}
          autoComplete={mode === "sign-up" ? "new-password" : "current-password"}
          aria-describedby={mode === "sign-up" ? id("password-hint") : undefined}
        />
        {mode === "sign-up" ? (
          <p id={id("password-hint")} className="text-xs text-fg-subtle">
            At least 12 characters.
          </p>
        ) : null}
      </div>
      {error ? (
        <p role="alert" className="text-sm text-fg">
          {error}
        </p>
      ) : null}
      <button type="submit" className="btn btn-primary" disabled={pending}>
        {pending ? "Please wait…" : mode === "sign-in" ? "Sign in" : "Create account"}
      </button>
      <p className="text-sm text-fg-muted">
        {mode === "sign-in" ? (
          <>
            New here?{" "}
            <Link href={`/sign-up${other}`} className="link">
              Create an account
            </Link>
          </>
        ) : (
          <>
            Already have an account?{" "}
            <Link href={`/sign-in${other}`} className="link">
              Sign in
            </Link>
          </>
        )}
      </p>
    </form>
  );
}
