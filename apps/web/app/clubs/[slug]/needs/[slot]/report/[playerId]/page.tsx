import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { GenerateReport } from "@/components/generate-report";
import { PageLoading } from "@/components/page-loading";
import { ReportMeta, ScoutingReportView } from "@/components/scouting-report";
import { SiteHeader } from "@/components/site-header";
import { getClubTargets, getPlayer } from "@/lib/api";
import { ApiAuthError, lookupReport } from "@/lib/api-auth";
import { requireUser } from "@/lib/session";
import { SLOTS } from "@/lib/types";

// Generic on purpose: the page is for signed-in users only.
export const metadata: Metadata = { title: "Scouting report · EPL AI Scout" };

type Props = PageProps<"/clubs/[slug]/needs/[slot]/report/[playerId]">;

export default function ReportPage({ params }: Props) {
  return (
    <Suspense fallback={<PageLoading label="Loading report…" />}>
      <ReportContent params={params} />
    </Suspense>
  );
}

async function ReportContent({ params }: Pick<Props, "params">) {
  const { slug, slot, playerId: rawId } = await params;
  await requireUser(`/clubs/${slug}/needs/${slot}/report/${rawId}`);
  const playerId = Number(rawId);
  if (!/^\d+$/.test(rawId) || !(SLOTS as readonly string[]).includes(slot)) notFound();

  const subject = { playerId, clubSlug: slug, slot };
  const [report, targets, player] = await Promise.all([
    lookupReport(subject).catch((e) => {
      // 404: unknown club, or the player isn't ranked for this need.
      if (e instanceof ApiAuthError && (e.status === 404 || e.status === 422)) return null;
      throw e;
    }),
    getClubTargets(slug, slot),
    getPlayer(rawId),
  ]);
  if (!report || !targets) notFound();

  const v = report.facts?.values;
  const name = String(v?.["player.name"] ?? player?.name ?? `Player ${playerId}`);
  const clubName = String(v?.["need.club"] ?? targets.club.name);
  const label = String(v?.["need.position"] ?? targets.label);
  const targetsHref = `/clubs/${slug}/needs/${slot}`;

  return (
    <>
      <SiteHeader season={targets.season} />
      <main className="container-page flex-1 py-6 sm:py-10">
        <div className="stack [--stack-gap:1.5rem]">
          <nav aria-label="Breadcrumb" className="text-xs text-fg-muted">
            <Link href="/" className="link-quiet">
              Clubs
            </Link>
            <span aria-hidden="true"> / </span>
            <Link href={`/clubs/${slug}`} className="link-quiet">
              {clubName}
            </Link>
            <span aria-hidden="true"> / </span>
            <Link href={targetsHref} className="link-quiet">
              {label} targets
            </Link>
            <span aria-hidden="true"> / </span>
            <span className="text-fg">{name}</span>
          </nav>

          <header className="flex flex-col gap-1">
            <h1 className="text-xl font-semibold break-words sm:text-2xl">Scouting report: {name}</h1>
            <p className="text-fg-muted">
              For {clubName}&apos;s {label.toLowerCase()} need.{" "}
              <Link href={`/players/${playerId}`} className="link">
                Player profile
              </Link>
            </p>
          </header>

          {report.status === "ready" && report.validated && report.report && report.facts ? (
            <>
              <ReportMeta report={report} />
              <ScoutingReportView draft={report.report} facts={report.facts} />
            </>
          ) : (
            // Every other state is the stored one; no draft is ever passed down.
            <GenerateReport
              key={`${report.status}-${report.attempted_at ?? ""}`}
              playerId={playerId}
              clubSlug={slug}
              slot={slot}
              name={name}
              initial={{
                status: report.status,
                reason: report.reason,
                attempt_number: report.attempt_number,
                attempted_at: report.attempted_at,
              }}
            />
          )}

          <p className="text-sm">
            <Link href={targetsHref} className="link">
              Back to {clubName}&apos;s {label.toLowerCase()} targets
            </Link>
          </p>
        </div>
      </main>
    </>
  );
}
