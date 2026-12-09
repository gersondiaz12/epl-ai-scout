import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { AccountNav } from "@/components/account-nav";
import { PageLoading } from "@/components/page-loading";
import { SiteHeader } from "@/components/site-header";
import { getMyReports } from "@/lib/api-auth";
import { formatDate, formatDateTime, formatNumber } from "@/lib/format";
import { validationLabel } from "@/lib/report-status";
import { requireUser } from "@/lib/session";
import type { ReportHistoryItem } from "@/lib/types";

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
  // FastAPI reads only this user's generations (the JWT's sub), never anyone else's.
  const history = await getMyReports();

  return (
    <>
      <SiteHeader current="reports" />
      <main className="container-page flex-1 py-6 sm:py-10">
        <div className="layout-sidebar">
          <AccountNav current="reports" role={user.role} />
          <div className="stack [--stack-gap:1.5rem]">
            <header className="flex flex-col gap-1">
              <h1 className="text-xl font-semibold sm:text-2xl">Scouting reports</h1>
              <p className="max-w-prose text-fg-muted">
                Every report you asked Claude to write, newest first. Only reports whose every
                number passed the check can be opened; failed drafts are never shown.
              </p>
            </header>

            {history.items.length ? (
              <section aria-labelledby="your-reports" className="panel">
                <div className="panel-header">
                  <h2 id="your-reports" className="font-semibold">
                    Your reports
                  </h2>
                  <span className="text-xs text-fg-muted">
                    {history.total > history.items.length ? (
                      <>
                        Newest <span className="num">{formatNumber(history.items.length)}</span> of{" "}
                      </>
                    ) : null}
                    <span className="num">{formatNumber(history.total)}</span>{" "}
                    {history.total === 1 ? "report" : "reports"}
                  </span>
                </div>
                <ul className="divide-y divide-border">
                  {history.items.map((item) => (
                    <HistoryRow key={item.generation_id} item={item} />
                  ))}
                </ul>
              </section>
            ) : (
              <section className="panel" aria-labelledby="no-reports">
                <div className="flex flex-col gap-2 px-4 py-6">
                  <h2 id="no-reports" className="font-semibold">
                    No reports yet
                  </h2>
                  <p className="max-w-prose text-fg-muted">
                    Open a club&apos;s{" "}
                    <Link href="/" className="link">
                      ranked targets
                    </Link>{" "}
                    and choose &ldquo;Scouting report&rdquo; on a player to have Claude explain
                    their ranking. Reports you write are listed here.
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

function HistoryRow({ item }: { item: ReportHistoryItem }) {
  const s = item.subject;
  const passed = item.validation_status === "passed" && item.report_id !== null;
  const needHref = `/clubs/${s.club_slug}/needs/${s.slot}/report/${s.player_id}`;
  return (
    <li className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-start sm:justify-between sm:gap-4">
      <div className="flex min-w-0 flex-col gap-0.5">
        <span className="font-medium break-words">
          {passed ? (
            <Link href={`/reports/${item.report_id}`} className="link-quiet">
              {s.player_name}
            </Link>
          ) : (
            s.player_name
          )}
        </span>
        <span className="text-sm text-fg-muted">
          {s.club_name} · {s.need_label} need
        </span>
        <span className="text-xs text-fg-muted">
          <time dateTime={item.finished_at}>{formatDateTime(item.finished_at)}</time> · ranking
          of {formatDate(item.as_of)} · <span className="num">{formatNumber(item.attempts)}</span>{" "}
          {item.attempts === 1 ? "draft" : "drafts"}
        </span>
      </div>
      <div className="flex shrink-0 flex-col items-start gap-1 sm:items-end">
        <span className="tag">
          {validationLabel(item.validation_status)}
        </span>
        {passed ? (
          <Link href={`/reports/${item.report_id}`} className="link text-sm">
            Open report
          </Link>
        ) : (
          <span className="text-xs text-fg-muted">
            Not shown.{" "}
            <Link href={needHref} className="link">
              This need&apos;s report page
            </Link>
          </span>
        )}
      </div>
    </li>
  );
}
