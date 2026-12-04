import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import { AuthForm } from "@/components/auth-form";
import { PageLoading } from "@/components/page-loading";
import { SiteHeader } from "@/components/site-header";
import { getCurrentUser, safeNext } from "@/lib/session";

export const metadata: Metadata = { title: "Create an account · EPL AI Scout" };

export default function SignUpPage({ searchParams }: PageProps<"/sign-up">) {
  return (
    <Suspense fallback={<PageLoading label="Loading…" />}>
      <SignUpContent searchParams={searchParams} />
    </Suspense>
  );
}

async function SignUpContent({ searchParams }: Pick<PageProps<"/sign-up">, "searchParams">) {
  const next = safeNext((await searchParams).next);
  if (await getCurrentUser()) redirect(next);
  return (
    <>
      <SiteHeader />
      <main className="container-page flex-1 py-6 sm:py-10">
        <div className="mx-auto flex max-w-sm flex-col gap-4">
          <header className="flex flex-col gap-1">
            <h1 className="text-xl font-semibold sm:text-2xl">Create an account</h1>
            <p className="text-fg-muted">
              New accounts are scouts. An operator account is set up separately.
            </p>
          </header>
          <AuthForm mode="sign-up" next={next} />
        </div>
      </main>
    </>
  );
}
