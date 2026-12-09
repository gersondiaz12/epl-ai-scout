import type { Metadata } from "next";
import { Suspense } from "react";
import { OperatorLoading } from "@/components/operator-loading";
import { EmptySlot } from "@/components/ui/empty-slot";
import { requireOperator } from "@/lib/session";

// Generic title: scouts get a 404 here, and the tab title shouldn't say the page exists.
export const metadata: Metadata = { title: "EPL AI Scout" };

export default function ValuationPage() {
  return (
    <Suspense fallback={<OperatorLoading label="Loading…" />}>
      <Content />
    </Suspense>
  );
}

async function Content() {
  // Checked here, not only in the layout: layouts don't re-render on navigation.
  await requireOperator("/operator/valuation");
  return (
    <>
      <header className="flex flex-col gap-1">
        <h1 className="text-xl font-semibold sm:text-2xl">Valuation</h1>
        <p className="text-fg-muted">The valuation models in use.</p>
      </header>
      <EmptySlot slot="operator-valuation" title="Active valuation models">
        The active model for each variant will be shown here with its version, training seasons and its validation and test metrics against the bar.
      </EmptySlot>
    </>
  );
}
