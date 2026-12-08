import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { GenerateReport } from "@/components/generate-report";
import { PageLoading } from "@/components/page-loading";
import { ScoutingReportView } from "@/components/scouting-report";
import { SiteHeader } from "@/components/site-header";
import { getClubTargets, getPlayer } from "@/lib/api";
import { ApiAuthError, lookupReport } from "@/lib/api-auth";
import { formatDate } from "@/lib/format";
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

          {report.status === "ready" && report.report && report.facts ? (
            <>
              <div className="flex flex-col gap-2">
                <p className="cluster text-xs text-fg-muted [--cluster-gap:0.5rem]">
                  <span className="tag">Numbers checked</span>
                  <span>Ranking of {formatDate(report.as_of)}</span>
                  <span aria-hidden="true">·</span>
                  <span>
                    Rules version <code className="font-mono">{report.config_version}</code>
                  </span>
                  <span aria-hidden="true">·</span>
                  <span>
                    Written by {report.model_served} on {formatDate(report.generated_at)}
                  </span>
                </p>
                <p className="max-w-prose text-sm text-fg-muted">
                  The ranking engine decided this player&apos;s place and scores; Claude only
                  explains them. Before this report was shown, every number in it was checked
                  against the figures under Sources (written as a correctly rounded value of one of
                  them, about the right player). Select a number to see its source.
                </p>
              </div>
              <ScoutingReportView draft={report.report} facts={report.facts} />
            </>
          ) : (
            <section className="panel" aria-labelledby="no-report">
              <div className="flex flex-col gap-3 px-4 py-6">
                <h2 id="no-report" className="font-semibold">
                  No report yet for this player and need
                </h2>
                <p className="max-w-prose text-fg-muted">
                  Claude can write a short report explaining why the ranking engine placed{" "}
                  {name} where it did, using only this player&apos;s figures for the need. Every
                  number is checked against those figures before anything is shown; if a draft
                  fails twice, no report is shown. Reports are saved, and a new one is written only
                  when the figures change.
                </p>
                <GenerateReport playerId={playerId} clubSlug={slug} slot={slot} />
              </div>
            </section>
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
