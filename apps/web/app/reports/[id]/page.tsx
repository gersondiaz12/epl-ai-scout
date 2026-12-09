import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { PageLoading } from "@/components/page-loading";
import { ReportMeta, ScoutingReportView } from "@/components/scouting-report";
import { SiteHeader } from "@/components/site-header";
import { ApiAuthError, getMyReport } from "@/lib/api-auth";
import { formatDate } from "@/lib/format";
import { requireUser } from "@/lib/session";

// Generic on purpose: the page is for its author only.
export const metadata: Metadata = { title: "Scouting report · EPL AI Scout" };

type Props = PageProps<"/reports/[id]">;

export default function StoredReportPage({ params }: Props) {
  return (
    <Suspense fallback={<PageLoading label="Loading report…" />}>
      <StoredReportContent params={params} />
    </Suspense>
  );
}

/**
 * One of the signed-in scout's own reports, exactly as stored: the validated
 * text and the facts it was checked against. FastAPI answers 404 for a report
 * another scout wrote, the same as for one that doesn't exist.
 */
async function StoredReportContent({ params }: Pick<Props, "params">) {
  const { id } = await params;
  await requireUser(`/reports/${id}`);
  if (!/^\d+$/.test(id) || Number(id) <= 0) notFound();
  const report = await getMyReport(Number(id)).catch((e) => {
    if (e instanceof ApiAuthError && (e.status === 404 || e.status === 422)) return null;
    throw e;
  });
  if (!report || report.status !== "ready" || !report.validated || !report.report || !report.facts) {
    notFound();
  }
  const s = report.subject;
  const needHref = `/clubs/${s.club_slug}/needs/${s.slot}/report/${s.player_id}`;

  return (
    <>
      <SiteHeader current="reports" />
      <main className="container-page flex-1 py-6 sm:py-10">
        <div className="stack [--stack-gap:1.5rem]">
          <nav aria-label="Breadcrumb" className="text-xs text-fg-muted">
            <Link href="/reports" className="link-quiet">
              Scouting reports
            </Link>
            <span aria-hidden="true"> / </span>
            <span className="text-fg">{s.player_name}</span>
          </nav>

          <header className="flex flex-col gap-1">
            <h1 className="text-xl font-semibold break-words sm:text-2xl">
              Scouting report: {s.player_name}
            </h1>
            <p className="text-fg-muted">
              For {s.club_name}&apos;s {s.need_label.toLowerCase()} need.{" "}
              <Link href={`/players/${s.player_id}`} className="link">
                Player profile
              </Link>
            </p>
          </header>

          <p className="max-w-prose text-sm text-fg-muted">
            This is the report as saved, from the ranking of {formatDate(report.as_of)}. Today&apos;s
            ranking may differ:{" "}
            <Link href={needHref} className="link">
              see this need&apos;s current report
            </Link>
            .
          </p>
          <ReportMeta report={report} />
          <ScoutingReportView draft={report.report} facts={report.facts} />

          <p className="text-sm">
            <Link href="/reports" className="link">
              Back to your reports
            </Link>
          </p>
        </div>
      </main>
    </>
  );
}
