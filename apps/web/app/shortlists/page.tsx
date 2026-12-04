import type { Metadata } from "next";
import { Suspense } from "react";
import { AccountNav } from "@/components/account-nav";
import { PageLoading } from "@/components/page-loading";
import { SiteHeader } from "@/components/site-header";
import { EmptySlot } from "@/components/ui/empty-slot";
import { requireUser } from "@/lib/session";

export const metadata: Metadata = { title: "Shortlists · EPL AI Scout" };

export default function ShortlistsPage() {
  return (
    <Suspense fallback={<PageLoading label="Loading shortlists…" />}>
      <ShortlistsContent />
    </Suspense>
  );
}

async function ShortlistsContent() {
  const user = await requireUser("/shortlists"); // signed-in scouts and operators only
  return (
    <>
      <SiteHeader current="shortlists" />
      <main className="container-page flex-1 py-6 sm:py-10">
        <div className="layout-sidebar">
          <AccountNav current="shortlists" role={user.role} />
          <div className="stack [--stack-gap:1.5rem]">
            <header className="flex flex-col gap-1">
              <h1 className="text-xl font-semibold sm:text-2xl">Shortlists</h1>
              <p className="text-fg-muted">Signed in as {user.name}.</p>
            </header>
            <EmptySlot slot="shortlists" title="Your shortlists">
              The players you shortlist for each squad need, with your notes, will be listed here.
            </EmptySlot>
          </div>
        </div>
      </main>
    </>
  );
}
