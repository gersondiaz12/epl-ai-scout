import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { AccountNav } from "@/components/account-nav";
import { PageLoading } from "@/components/page-loading";
import { CreateShortlistForm } from "@/components/shortlist-forms";
import { SiteHeader } from "@/components/site-header";
import { db } from "@/db";
import { formatDate, formatNumber } from "@/lib/format";
import { requireUser } from "@/lib/session";
import { listShortlists } from "@/lib/shortlists";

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
  const lists = await listShortlists(db, user.id); // only this user's lists

  return (
    <>
      <SiteHeader current="shortlists" />
      <main className="container-page flex-1 py-6 sm:py-10">
        <div className="layout-sidebar">
          <AccountNav current="shortlists" role={user.role} />
          <div className="stack [--stack-gap:1.5rem]">
            <header className="flex flex-col gap-1">
              <h1 className="text-xl font-semibold sm:text-2xl">Shortlists</h1>
              <p className="text-fg-muted">
                Players you&apos;re following up. Add them from a club&apos;s ranked targets or a
                player&apos;s page.
              </p>
            </header>

            <section className="panel p-4">
              <CreateShortlistForm />
            </section>

            {lists.length ? (
              <section aria-labelledby="your-lists" className="panel">
                <div className="panel-header">
                  <h2 id="your-lists" className="font-semibold">
                    Your shortlists
                  </h2>
                  <span className="text-xs text-fg-muted">
                    <span className="num">{formatNumber(lists.length)}</span>{" "}
                    {lists.length === 1 ? "list" : "lists"}
                  </span>
                </div>
                <ul className="divide-y divide-border">
                  {lists.map((l) => (
                    <li key={l.id}>
                      <Link
                        href={`/shortlists/${l.id}`}
                        className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 px-4 py-3 hover:bg-surface-hover"
                      >
                        <span className="min-w-0 font-medium break-words">{l.name}</span>
                        <span className="text-xs text-fg-muted">
                          <span className="num">{formatNumber(l.players)}</span>{" "}
                          {l.players === 1 ? "player" : "players"} · updated{" "}
                          {formatDate(l.updatedAt.toISOString())}
                        </span>
                      </Link>
                    </li>
                  ))}
                </ul>
              </section>
            ) : (
              <section className="panel" aria-labelledby="no-lists">
                <div className="flex flex-col gap-2 px-4 py-6">
                  <h2 id="no-lists" className="font-semibold">
                    No shortlists yet
                  </h2>
                  <p className="text-fg-muted">
                    Name one above, or start one while browsing: &ldquo;Add to shortlist&rdquo; on a
                    club&apos;s{" "}
                    <Link href="/" className="link">
                      ranked targets
                    </Link>{" "}
                    or a{" "}
                    <Link href="/players" className="link">
                      player&apos;s page
                    </Link>{" "}
                    can create a new list as it adds them.
                  </p>
                </div>
              </section>
            )}
          </div>
        </div>
      </main>
    </>
  );
}
