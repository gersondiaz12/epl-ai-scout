import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { connection } from "next/server";
import { Suspense } from "react";
import { ClubSwitcher } from "@/components/club-switcher";
import { DataSourceNote } from "@/components/data-source-note";
import { PageLoading } from "@/components/page-loading";
import { SiteHeader } from "@/components/site-header";
import { NotAvailable } from "@/components/ui/not-available";
import { Severity } from "@/components/ui/severity";
import { formatDate, formatMinutes, formatNumber, formatPercent } from "@/lib/format";
import { getClubs, getClubTargets } from "@/lib/api";
import type { Target } from "@/lib/types";

type ComponentKey = keyof Target["components"];

const COLUMNS: { key: ComponentKey; label: string; title: string }[] = [
  { key: "position_fit", label: "Fit", title: "Position fit" },
  { key: "performance", label: "Perf", title: "Performance against the club's incumbents" },
  { key: "style", label: "Style", title: "Style similarity to players the club does well with" },
  { key: "age_fit", label: "Age", title: "Age fit" },
  { key: "value_gap", label: "Value", title: "Predicted value against Transfermarkt value" },
];

const EXCLUDED_LABELS: Record<string, string> = {
  own_club: "already at the club",
  under_270_minutes: "under 270 league minutes",
};

export async function generateMetadata({
  params,
}: PageProps<"/clubs/[slug]/needs/[slot]">): Promise<Metadata> {
  await connection();
  const { slug, slot } = await params;
  const t = await getClubTargets(slug, slot).catch(() => null);
  return {
    title: t ? `${t.club.name} ${t.label.toLowerCase()} targets · EPL AI Scout` : "EPL AI Scout",
  };
}

export default function TargetsPage({ params }: PageProps<"/clubs/[slug]/needs/[slot]">) {
  return (
    <Suspense fallback={<PageLoading label="Ranking targets…" />}>
      <TargetsContent params={params} />
    </Suspense>
  );
}

function ComponentCell({ target, k }: { target: Target; k: ComponentKey }) {
  const c = target.components[k];
  const raw = c.raw as Record<string, number | null | undefined>;
  return (
    <>
      <td className="num" title={c.missing ? `No data (${c.missing}): scored neutral` : undefined}>
        {formatNumber(c.score, 2)}
        {c.missing ? <span className="text-fg-subtle">*</span> : null}
      </td>
      {k === "performance" ? (
        <td className="num text-fg-muted">{formatNumber(raw.candidate, 0)}</td>
      ) : null}
    </>
  );
}

async function TargetsContent({ params }: Pick<PageProps<"/clubs/[slug]/needs/[slot]">, "params">) {
  await connection();
  const { slug, slot } = await params;
  const [t, clubs] = await Promise.all([getClubTargets(slug, slot), getClubs()]);
  if (!t) notFound();
  const club = clubs.find((c) => c.slug === slug);
  if (!club) notFound();
  const label = t.label.toLowerCase();
  const succeeds = t.successful_players.players as {
    player_id: number;
    name: string;
    main_slot: string;
    performance: number;
  }[];
  const excluded = Object.entries(t.excluded);

  return (
    <>
      <SiteHeader season={t.season}>
        <ClubSwitcher key={club.slug} clubs={clubs} current={club} suffix={`/needs/${t.slot}`} />
      </SiteHeader>

      <main className="container-page flex-1 py-6 sm:py-10">
        <div className="stack [--stack-gap:1.5rem]">
          <nav aria-label="Breadcrumb" className="text-xs text-fg-muted">
            <Link href="/" className="link-quiet">
              Clubs
            </Link>
            <span aria-hidden="true"> / </span>
            <Link href={`/clubs/${slug}`} className="link-quiet">
              {club.name}
            </Link>
            <span aria-hidden="true"> / </span>
            <Link href={`/clubs/${slug}/needs`} className="link-quiet">
              Squad needs
            </Link>
            <span aria-hidden="true"> / </span>
            <span className="text-fg">{t.label}</span>
          </nav>

          <header className="flex flex-col gap-1">
            <h1 className="text-xl font-semibold sm:text-2xl">
              {t.label} targets for {club.name}
            </h1>
            <p className="cluster text-fg-muted [--cluster-gap:0.5rem]">
              <span>
                Need #{formatNumber(t.need.rank)} · score{" "}
                <span className="num font-semibold text-fg">{formatNumber(t.need.score, 2)}</span>
              </span>
              <Severity value={t.need.severity} />
            </p>
          </header>

          <div className="chart-block">
            <section className="panel" aria-labelledby="targets-heading">
              <div className="panel-header flex-wrap items-center">
                <h2 id="targets-heading" className="font-semibold">
                  {formatNumber(t.candidates.length)} of {formatNumber(t.candidates_total)}{" "}
                  candidates
                </h2>
                <p className="text-xs text-fg-muted">As of {formatDate(t.as_of)}</p>
              </div>
              <div className="table-scroll table-scroll--sticky-header rounded-t-none border-0">
                <table className="data-table">
                  <caption className="sr-only">
                    League players ranked for {club.name}&apos;s {label} need, best first, with
                    each component score.
                  </caption>
                  <thead>
                    <tr>
                      <th scope="col" className="num">
                        #
                      </th>
                      <th scope="col" className="col-sticky">
                        Player
                      </th>
                      <th scope="col">Club</th>
                      <th scope="col" className="num">
                        Age
                      </th>
                      <th scope="col" className="num" title="League minutes this season">
                        Mins
                      </th>
                      <th scope="col" className="num" title="Weighted mean of the components">
                        Score
                      </th>
                      {COLUMNS.flatMap((col) => [
                        <th
                          key={col.key}
                          scope="col"
                          className="num"
                          title={`${col.title} (weight ${formatPercent(t.weights[col.key], 0)})`}
                        >
                          {col.label}
                        </th>,
                        ...(col.key === "performance"
                          ? [
                              <th
                                key="pctl"
                                scope="col"
                                className="num"
                                title="The candidate's per-90 percentile in this position"
                              >
                                Pctl
                              </th>,
                            ]
                          : []),
                      ])}
                    </tr>
                  </thead>
                  <tbody>
                    {t.candidates.map((r) => (
                      <tr key={r.player_id}>
                        <td className="num text-fg-subtle">{formatNumber(r.rank)}</td>
                        <th scope="row" className="col-sticky font-medium">
                          <Link
                            href={`/players/${r.player_id}`}
                            className="link-quiet block max-w-[9.5rem] truncate sm:max-w-none"
                            title={r.name}
                          >
                            {r.name}
                          </Link>
                        </th>
                        <td>
                          <Link href={`/clubs/${r.club.slug}`} className="link-quiet">
                            {r.club.name}
                          </Link>
                        </td>
                        <td className="num">
                          {r.age === null ? <NotAvailable /> : formatNumber(r.age)}
                        </td>
                        <td className="num">{formatMinutes(r.minutes)}</td>
                        <td className="num font-semibold">{formatNumber(r.score, 2)}</td>
                        {COLUMNS.map((col) => (
                          <ComponentCell key={col.key} target={r} k={col.key} />
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>

            <div className="chart-note flex flex-col gap-2">
              <p>
                Each candidate is scored from 0 to 1 on five measures, then ranked by their
                weighted mean:{" "}
                {COLUMNS.map((col, i) => (
                  <span key={col.key}>
                    {i ? ", " : ""}
                    {col.title[0].toLowerCase() + col.title.slice(1)} (
                    {formatPercent(t.weights[col.key], 0)})
                  </span>
                ))}
                .
              </p>
              <p>
                Performance compares the candidate&apos;s per-90 percentile in the {label} pool
                (Pctl) with {club.name}&apos;s current {label} players, who average{" "}
                {t.incumbent_level === null ? (
                  "nothing measurable yet"
                ) : (
                  <span className="num">{formatNumber(t.incumbent_level, 0)}</span>
                )}
                . Equal percentiles score 0.5.
              </p>
              <p>
                {succeeds.length ? (
                  <>
                    Style compares candidates with players {club.name} does well with:{" "}
                    {succeeds.map((p, i) => (
                      <span key={p.player_id}>
                        {i ? ", " : ""}
                        <Link href={`/players/${p.player_id}`} className="link">
                          {p.name}
                        </Link>{" "}
                        ({p.main_slot}, <span className="num">{formatNumber(p.performance, 0)}</span>)
                      </span>
                    ))}
                    .
                  </>
                ) : (
                  <>
                    {club.name} has no player who meets the bar for style comparison (60th
                    percentile in their own position with half the club&apos;s minutes), so style
                    is neutral for everyone.
                  </>
                )}
              </p>
              <p>
                * No data for that measure, so it counts as a neutral 0.5.
                {excluded.length ? (
                  <>
                    {" "}
                    Not ranked:{" "}
                    {excluded
                      .map(([k, n]) => `${formatNumber(n)} ${EXCLUDED_LABELS[k] ?? k}`)
                      .join(", ")}
                    .
                  </>
                ) : null}
              </p>
              <p className="text-xs text-fg-subtle">
                Rules version <code className="font-mono">{t.config_version}</code>
              </p>
            </div>
          </div>

          <DataSourceNote />
        </div>
      </main>
    </>
  );
}
