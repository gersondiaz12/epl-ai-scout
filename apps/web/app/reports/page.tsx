import type { Metadata } from "next";
import { Suspense } from "react";
import { AccountNav } from "@/components/account-nav";
import { PageLoading } from "@/components/page-loading";
import { SiteHeader } from "@/components/site-header";
import { EmptySlot } from "@/components/ui/empty-slot";
import { requireUser } from "@/lib/session";

export const metadata: Metadata = { title: "Scouting reports · EPL AI Scout" };

export default function ReportsPage() {
  return (
    <Suspense fallback={<PageLoading label="Loading reports…" />}>
      <ReportsContent />
    </Suspense>
  );
}

async function ReportsContent() {
  const user = await requireUser("/reports"); // signed-in scouts and operators only
  return (
    <>
      <SiteHeader current="reports" />
      <main className="container-page flex-1 py-6 sm:py-10">
        <div className="layout-sidebar">
          <AccountNav current="reports" role={user.role} />
          <div className="stack [--stack-gap:1.5rem]">
            <header className="flex flex-col gap-1">
              <h1 className="text-xl font-semibold sm:text-2xl">Scouting reports</h1>
              <p className="text-fg-muted">Signed in as {user.name}.</p>
            </header>
            <EmptySlot slot="reports" title="Your scouting reports">
              Your written reports on players, with the figures they cite, will be listed here.
            </EmptySlot>
          </div>
        </div>
      </main>
    </>
  );
}
