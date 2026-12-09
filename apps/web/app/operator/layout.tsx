import { Suspense } from "react";
import { AccountNav } from "@/components/account-nav";
import { OperatorNav } from "@/components/operator-nav";
import { PageLoading } from "@/components/page-loading";
import { SiteHeader } from "@/components/site-header";
import { requireOperator } from "@/lib/session";

/**
 * The operator console's frame: header, account nav and section tabs.
 *
 * The role check here only keeps the frame from rendering for scouts (they
 * get a 404). It is NOT what protects the console: layouts don't re-render on
 * client navigation, so every page under /operator and every operator server
 * action calls requireOperator() itself, and FastAPI checks the role again.
 * tests/operator-guards.test.ts enforces that.
 */
export default function OperatorLayout({ children }: LayoutProps<"/operator">) {
  return (
    <Suspense fallback={<PageLoading label="Loading…" />}>
      <OperatorFrame>{children}</OperatorFrame>
    </Suspense>
  );
}

async function OperatorFrame({ children }: { children: React.ReactNode }) {
  const user = await requireOperator("/operator");
  return (
    <>
      <SiteHeader />
      <main className="container-page flex-1 py-6 sm:py-10">
        <div className="layout-sidebar">
          <AccountNav current="operator" role={user.role} />
          <div className="stack [--stack-gap:1.5rem]">
            <OperatorNav />
            {children}
          </div>
        </div>
      </main>
    </>
  );
}
