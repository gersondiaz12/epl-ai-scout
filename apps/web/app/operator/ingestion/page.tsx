import type { Metadata } from "next";
import { Suspense } from "react";
import { OperatorLoading } from "@/components/operator-loading";
import { EmptySlot } from "@/components/ui/empty-slot";
import { requireOperator } from "@/lib/session";

// Generic title: scouts get a 404 here, and the tab title shouldn't say the page exists.
export const metadata: Metadata = { title: "EPL AI Scout" };

export default function IngestionPage() {
  return (
    <Suspense fallback={<OperatorLoading label="Loading…" />}>
      <Content />
    </Suspense>
  );
}

async function Content() {
  // Checked here, not only in the layout: layouts don't re-render on navigation.
  await requireOperator("/operator/ingestion");
  return (
    <>
      <header className="flex flex-col gap-1">
        <h1 className="text-xl font-semibold sm:text-2xl">Ingestion</h1>
        <p className="text-fg-muted">What each ingestion job did, and re-runs.</p>
      </header>
      <EmptySlot slot="operator-ingestion" title="Ingestion runs">
        Each ingestion job&apos;s runs will be listed here with their row counts, skipped records by reason and any failure, with a way to queue a re-run.
      </EmptySlot>
    </>
  );
}
