import type { Metadata } from "next";
import { Suspense } from "react";
import { OperatorLoading } from "@/components/operator-loading";
import { EmptySlot } from "@/components/ui/empty-slot";
import { requireOperator } from "@/lib/session";

// Generic title: scouts get a 404 here, and the tab title shouldn't say the page exists.
export const metadata: Metadata = { title: "EPL AI Scout" };

export default function IdentityPage() {
  return (
    <Suspense fallback={<OperatorLoading label="Loading…" />}>
      <Content />
    </Suspense>
  );
}

async function Content() {
  // Checked here, not only in the layout: layouts don't re-render on navigation.
  await requireOperator("/operator/identity");
  return (
    <>
      <header className="flex flex-col gap-1">
        <h1 className="text-xl font-semibold sm:text-2xl">Identity</h1>
        <p className="text-fg-muted">Players the matcher couldn&apos;t link, with their candidates and the reason.</p>
      </header>
      <EmptySlot slot="operator-identity" title="Unmatched records">
        Each unmatched record will be listed here with its candidate players and why matching failed, so you can confirm a match, reject every candidate, or mark it as having no counterpart.
      </EmptySlot>
    </>
  );
}
