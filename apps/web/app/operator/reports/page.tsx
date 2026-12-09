import type { Metadata } from "next";
import { Suspense } from "react";
import { OperatorLoading } from "@/components/operator-loading";
import { EmptySlot } from "@/components/ui/empty-slot";
import { requireOperator } from "@/lib/session";

// Generic title: scouts get a 404 here, and the tab title shouldn't say the page exists.
export const metadata: Metadata = { title: "EPL AI Scout" };

export default function ReportChecksPage() {
  return (
    <Suspense fallback={<OperatorLoading label="Loading…" />}>
      <Content />
    </Suspense>
  );
}

async function Content() {
  // Checked here, not only in the layout: layouts don't re-render on navigation.
  await requireOperator("/operator/reports");
  return (
    <>
      <header className="flex flex-col gap-1">
        <h1 className="text-xl font-semibold sm:text-2xl">Report checks</h1>
        <p className="text-fg-muted">Scouting report drafts that failed the number check.</p>
      </header>
      <EmptySlot slot="operator-reports" title="Validation failures">
        Recent report drafts that failed the grounding validator will be listed here with every claim that failed and why.
      </EmptySlot>
    </>
  );
}
