"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  type FocusEvent,
  type FormEvent,
  type KeyboardEvent,
  useEffect,
  useRef,
  useState,
} from "react";
import { flushSync } from "react-dom";
import { authClient } from "@/lib/auth-client";

type Mode = "sign-in" | "sign-up";
type Field = "name" | "email" | "password";
type FieldErrors = Partial<Record<Field, string>>;
type FormAlert = { message: string; signInInstead?: boolean; rateLimited?: boolean };

/** Must match lib/auth.ts (emailAndPassword) and the name column. */
const PASSWORD_MIN = 12;
const PASSWORD_MAX = 128;
const NAME_MAX = 100;
const RATE_LIMIT_FALLBACK_SECONDS = 60;
const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

const FIELDS_IN_ORDER: Field[] = ["name", "email", "password"];

/** One message per problem, written as what to do next. */
function validate(mode: Mode, field: Field, raw: string): string | undefined {
  const value = field === "password" ? raw : raw.trim();
  switch (field) {
    case "name":
      if (!value) return "Enter your name.";
      if (value.length > NAME_MAX) return `Use at most ${NAME_MAX} characters.`;
      return undefined;
    case "email":
      if (!value) return "Enter your email address.";
      if (!EMAIL_PATTERN.test(value)) return "Enter an email address like name@example.com.";
      return undefined;
    case "password":
      if (!value) return mode === "sign-in" ? "Enter your password." : "Choose a password.";
      if (value.length > PASSWORD_MAX) return `Use at most ${PASSWORD_MAX} characters.`;
      if (mode === "sign-up" && value.length < PASSWORD_MIN) {
        return `Use at least ${PASSWORD_MIN} characters (${value.length} so far).`;
      }
      return undefined;
  }
}

type ServerError = { status: number; code?: string };

/** Better Auth's answer → a field error or a form alert. Sign-in never says whether the email exists. */
function fromServer(mode: Mode, error: ServerError): { field?: FieldErrors; alert?: FormAlert } {
  switch (error.code) {
    case "INVALID_EMAIL_OR_PASSWORD":
      return { alert: { message: "That email and password don't match an account." } };
    case "USER_ALREADY_EXISTS":
    case "USER_ALREADY_EXISTS_USE_ANOTHER_EMAIL":
      return {
        field: { email: "There's already an account with this email." },
        alert: { message: "Already have an account with this email?", signInInstead: true },
      };
    case "PASSWORD_TOO_SHORT":
      return { field: { password: `Use at least ${PASSWORD_MIN} characters.` } };
    case "PASSWORD_TOO_LONG":
      return { field: { password: `Use at most ${PASSWORD_MAX} characters.` } };
    case "INVALID_EMAIL":
      return { field: { email: "Enter an email address like name@example.com." } };
  }
  return {
    alert: {
      message:
        mode === "sign-in"
          ? "Couldn't sign you in. Try again."
          : "Couldn't create your account. Try again.",
    },
  };
}

/**
 * Email + password sign-in or sign-up.
 *
 * - Fields are checked when you leave them and again on submit, with the
 *   same rules as the server; the first field with a problem gets focus.
 * - While a request is in flight the whole form is locked and the button says
 *   what's happening. On success it stays locked until the next page loads.
 * - Server errors land on the field they concern, or above the form. Too many
 *   attempts shows a countdown and keeps the button off until it ends.
 *
 * `next` is the post-sign-in destination, already checked same-site.
 */
export function AuthForm({ mode, next }: { mode: Mode; next: string }) {
  const router = useRouter();
  const formRef = useRef<HTMLFormElement>(null);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [alert, setAlert] = useState<FormAlert | null>(null);
  const [pending, setPending] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [capsLock, setCapsLock] = useState(false);
  const [retryIn, setRetryIn] = useState(0);

  const fields = mode === "sign-up" ? FIELDS_IN_ORDER : FIELDS_IN_ORDER.slice(1);
  const id = (part: string) => `${mode}-${part}`;
  const blocked = retryIn > 0;
  // A rate-limit message disappears by itself when the countdown ends.
  const shownAlert = alert && (!alert.rateLimited || blocked) ? alert : null;

  // Count down a rate limit, one second at a time.
  useEffect(() => {
    if (retryIn <= 0) return;
    const timer = setTimeout(() => setRetryIn((s) => s - 1), 1000);
    return () => clearTimeout(timer);
  }, [retryIn]);

  function input(field: Field): HTMLInputElement | null {
    return formRef.current?.elements.namedItem(field) as HTMLInputElement | null;
  }

  // Re-enable the form now, so a field can take focus straight after.
  function unlock() {
    flushSync(() => setPending(false));
  }

  function focusField(field: Field) {
    input(field)?.focus();
  }

  // Check a field when you leave it, but not an untouched empty one.
  function onBlur(event: FocusEvent<HTMLInputElement>) {
    const field = event.target.name as Field;
    if (!event.target.value && !errors[field]) return;
    setErrors((e) => ({ ...e, [field]: validate(mode, field, event.target.value) }));
  }

  // Once a field shows an error, clear it as soon as it's fixed.
  function onInput(event: FormEvent<HTMLInputElement>) {
    const field = event.currentTarget.name as Field;
    if (!errors[field]) return;
    const message = validate(mode, field, event.currentTarget.value);
    if (!message) setErrors((e) => ({ ...e, [field]: undefined }));
  }

  function onPasswordKey(event: KeyboardEvent<HTMLInputElement>) {
    setCapsLock(event.getModifierState("CapsLock"));
  }

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending || blocked) return;
    const form = new FormData(event.currentTarget);
    const values = Object.fromEntries(fields.map((f) => [f, String(form.get(f) ?? "")])) as Record<
      Field,
      string
    >;

    const found: FieldErrors = {};
    for (const f of fields) found[f] = validate(mode, f, values[f]);
    setErrors(found);
    setAlert(null);
    const firstInvalid = fields.find((f) => found[f]);
    if (firstInvalid) {
      focusField(firstInvalid);
      return;
    }

    setPending(true);
    let retryAfter: number | null = null;
    const fetchOptions = {
      onError: (ctx: { response: Response }) => {
        const header = Number(ctx.response.headers.get("X-Retry-After"));
        retryAfter = Number.isFinite(header) && header > 0 ? header : null;
      },
    };
    let error: ServerError | null = null;
    try {
      const email = values.email.trim();
      const result =
        mode === "sign-in"
          ? await authClient.signIn.email({ email, password: values.password }, fetchOptions)
          : await authClient.signUp.email(
              { email, password: values.password, name: values.name.trim() },
              fetchOptions,
            );
      error = result.error;
    } catch {
      unlock();
      setAlert({ message: "Couldn't reach EPL AI Scout. Check your connection and try again." });
      return;
    }

    if (!error) {
      // Stay locked while the destination loads.
      router.replace(next);
      router.refresh();
      return;
    }

    unlock();
    if (error.status === 429) {
      const seconds = retryAfter ?? RATE_LIMIT_FALLBACK_SECONDS;
      setRetryIn(seconds);
      setAlert({ message: "Too many attempts from this connection.", rateLimited: true });
      return;
    }
    const mapped = fromServer(mode, error);
    if (mapped.field) setErrors(mapped.field);
    setAlert(mapped.alert ?? null);
    if (error.code === "INVALID_EMAIL_OR_PASSWORD") {
      const pw = input("password");
      if (pw) pw.value = "";
      focusField("password");
    } else {
      const field = FIELDS_IN_ORDER.find((f) => mapped.field?.[f]);
      if (field) focusField(field);
    }
  }

  const describedBy = (field: Field, ...extra: (string | false)[]) =>
    [errors[field] ? id(`${field}-error`) : "", ...extra].filter(Boolean).join(" ") || undefined;

  const otherHref = `${mode === "sign-in" ? "/sign-up" : "/sign-in"}?next=${encodeURIComponent(next)}`;
  const busyLabel = mode === "sign-in" ? "Signing in…" : "Creating your account…";
  const idleLabel = mode === "sign-in" ? "Sign in" : "Create account";

  return (
    <form
      ref={formRef}
      onSubmit={onSubmit}
      noValidate
      aria-busy={pending}
      aria-label={mode === "sign-in" ? "Sign in" : "Create an account"}
      className="panel flex flex-col gap-4 p-4 sm:p-6"
    >
      {shownAlert ? (
        <div role="alert" className="form-alert">
          <p>
            {shownAlert.message}
            {blocked ? (
              <>
                {" "}
                Try again in <span className="num">{retryIn}</span>{" "}
                {retryIn === 1 ? "second" : "seconds"}.
              </>
            ) : null}
          </p>
          {shownAlert.signInInstead ? (
            <p className="mt-1">
              <Link href={`/sign-in?next=${encodeURIComponent(next)}`} className="link">
                Sign in instead
              </Link>
            </p>
          ) : null}
        </div>
      ) : null}

      {/* A disabled fieldset locks every input while the request runs. */}
      <fieldset disabled={pending} className="flex flex-col gap-4">
        {mode === "sign-up" ? (
          <div className="flex flex-col gap-1.5">
            <label htmlFor={id("name")} className="text-xs text-fg-muted">
              Name
            </label>
            <input
              id={id("name")}
              name="name"
              className="input"
              autoComplete="name"
              maxLength={NAME_MAX}
              required
              aria-invalid={errors.name ? true : undefined}
              aria-describedby={describedBy("name")}
              onBlur={onBlur}
              onInput={onInput}
            />
            {errors.name ? (
              <p id={id("name-error")} className="field-error">
                {errors.name}
              </p>
            ) : null}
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
            inputMode="email"
            className="input"
            autoComplete={mode === "sign-in" ? "username" : "email"}
            spellCheck={false}
            autoCapitalize="none"
            required
            aria-invalid={errors.email ? true : undefined}
            aria-describedby={describedBy("email")}
            onBlur={onBlur}
            onInput={onInput}
          />
          {errors.email ? (
            <p id={id("email-error")} className="field-error">
              {errors.email}
            </p>
          ) : null}
        </div>

        <div className="flex flex-col gap-1.5">
          <label htmlFor={id("password")} className="text-xs text-fg-muted">
            Password
          </label>
          <div className="relative">
            <input
              id={id("password")}
              name="password"
              type={showPassword ? "text" : "password"}
              className="input pr-16"
              autoComplete={mode === "sign-up" ? "new-password" : "current-password"}
              maxLength={PASSWORD_MAX}
              required
              aria-invalid={errors.password ? true : undefined}
              aria-describedby={describedBy(
                "password",
                mode === "sign-up" && id("password-hint"),
                capsLock && id("password-caps"),
              )}
              onBlur={onBlur}
              onInput={onInput}
              onKeyDown={onPasswordKey}
              onKeyUp={onPasswordKey}
            />
            <button
              type="button"
              className="btn btn-ghost btn-sm absolute top-1/2 right-1 -translate-y-1/2"
              aria-controls={id("password")}
              aria-pressed={showPassword}
              onClick={() => setShowPassword((s) => !s)}
            >
              {showPassword ? "Hide" : "Show"}
            </button>
          </div>
          {errors.password ? (
            <p id={id("password-error")} className="field-error">
              {errors.password}
            </p>
          ) : null}
          {mode === "sign-up" ? (
            <p id={id("password-hint")} className="text-xs text-fg-subtle">
              At least {PASSWORD_MIN} characters. A short phrase is easy to remember and hard to
              guess.
            </p>
          ) : null}
          {capsLock ? (
            <p id={id("password-caps")} className="text-xs text-fg-muted" role="status">
              Caps Lock is on.
            </p>
          ) : null}
        </div>

        <button type="submit" className="btn btn-primary" disabled={blocked}>
          {pending ? (
            <>
              <span
                aria-hidden="true"
                className="size-3.5 animate-spin rounded-full border-2 border-current border-r-transparent"
              />
              {busyLabel}
            </>
          ) : (
            idleLabel
          )}
        </button>
      </fieldset>

      <p className="text-sm text-fg-muted">
        {mode === "sign-in" ? "New here? " : "Already have an account? "}
        <Link href={otherHref} className="link">
          {mode === "sign-in" ? "Create an account" : "Sign in"}
        </Link>
      </p>
    </form>
  );
}
