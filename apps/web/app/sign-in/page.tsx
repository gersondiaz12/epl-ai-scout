import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import { AuthForm } from "@/components/auth-form";
import { PageLoading } from "@/components/page-loading";
import { SiteHeader } from "@/components/site-header";
import { getCurrentUser, safeNext } from "@/lib/session";

export const metadata: Metadata = { title: "Sign in · EPL AI Scout" };

export default function SignInPage({ searchParams }: PageProps<"/sign-in">) {
  return (
    <Suspense fallback={<PageLoading label="Loading…" />}>
      <SignInContent searchParams={searchParams} />
    </Suspense>
  );
}

async function SignInContent({ searchParams }: Pick<PageProps<"/sign-in">, "searchParams">) {
  const next = safeNext((await searchParams).next);
  if (await getCurrentUser()) redirect(next);
  return (
    <>
      <SiteHeader />
      <main className="container-page flex-1 py-6 sm:py-10">
        <div className="mx-auto flex max-w-sm flex-col gap-4">
          <header className="flex flex-col gap-1">
            <h1 className="text-xl font-semibold sm:text-2xl">Sign in</h1>
            <p className="text-fg-muted">
              {next === "/"
                ? "Shortlists and scouting reports need an account."
                : "Sign in to continue to the page you asked for."}
            </p>
          </header>
          <AuthForm mode="sign-in" next={next} />
        </div>
      </main>
    </>
  );
}
