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

const COLUMNS: { key: ComponentKey; title: string; long: string }[] = [
  { key: "position_fit", title: "Position", long: "Position fit" },
  { key: "performance", title: "Performance", long: "Performance against the club's incumbents" },
  { key: "style", title: "Style", long: "Style similarity to players the club does well with" },
  { key: "age_fit", title: "Age", long: "Age fit" },
  { key: "value_gap", title: "Value", long: "Predicted value against Transfermarkt value" },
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

function CandidateCard({ target: r, weights }: { target: Target; weights: Record<string, number> }) {
  const headingId = `candidate-${r.player_id}`;
  return (
    <li>
      <article className="panel" aria-labelledby={headingId}>
        <div className="panel-header flex-wrap items-start">
          <div className="flex min-w-0 items-baseline gap-3">
            <span className="num text-lg font-semibold text-fg-subtle">{formatNumber(r.rank)}</span>
            <div className="flex min-w-0 flex-col gap-1">
              <h3 id={headingId} className="font-semibold">
                <Link href={`/players/${r.player_id}`} className="link-quiet">
                  {r.name}
                </Link>
              </h3>
              <p className="cluster text-xs text-fg-muted [--cluster-gap:0.375rem]">
                <Link href={`/clubs/${r.club.slug}`} className="link-quiet">
                  {r.club.name}
                </Link>
                <span aria-hidden="true">·</span>
                <span>Age {r.age === null ? <NotAvailable /> : formatNumber(r.age)}</span>
                <span aria-hidden="true">·</span>
                <span>
                  <span className="num">{formatMinutes(r.minutes)}</span> league mins this season
                </span>
              </p>
            </div>
          </div>
          <div className="flex flex-col items-end gap-1 text-right">
            <span className="text-xs text-fg-muted">
              Score <span className="num text-lg font-semibold text-fg">{formatNumber(r.score, 2)}</span>
            </span>
            {r.ranking_note ? (
              <span className="max-w-xs text-xs text-fg-muted">{r.ranking_note}</span>
            ) : null}
          </div>
        </div>
        <dl className="grid gap-px bg-border sm:grid-cols-2 xl:grid-cols-5">
          {COLUMNS.map((col) => {
            const c = r.components[col.key];
            return (
              <div
                key={col.key}
                className="flex flex-col gap-1.5 bg-surface p-3 sm:last:col-span-2 xl:last:col-span-1"
              >
                <dt className="flex items-baseline justify-between gap-2">
                  <span className="eyebrow">{col.title}</span>
                  <span className="text-2xs text-fg-subtle">
                    weight {formatPercent(weights[col.key], 0)}
                  </span>
                </dt>
                <dd className="flex items-baseline justify-between gap-2">
                  <span className="num text-base font-semibold">
                    {formatNumber(c.score, 2)}
                    {c.missing ? (
                      <span className="tag ml-2 font-normal" title={c.missing}>
                        No data
                      </span>
                    ) : null}
                  </span>
                  <span className="text-xs text-fg-muted">
                    adds <span className="num text-fg">{formatNumber(c.contribution, 3)}</span>
                  </span>
                </dd>
                <dd className="text-xs leading-relaxed text-fg-muted">{c.reason}</dd>
              </div>
            );
          })}
        </dl>
      </article>
    </li>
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
            <section className="flex flex-col gap-3" aria-labelledby="targets-heading">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h2 id="targets-heading" className="font-semibold">
                  {formatNumber(t.candidates.length)} of {formatNumber(t.candidates_total)}{" "}
                  candidates, best first
                </h2>
                <p className="text-xs text-fg-muted">As of {formatDate(t.as_of)}</p>
              </div>
              <ol className="flex flex-col gap-3">
                {t.candidates.map((r) => (
                  <CandidateCard key={r.player_id} target={r} weights={t.weights} />
                ))}
              </ol>
            </section>

            <div className="chart-note flex flex-col gap-2">
              <p>
                Each candidate is scored from 0 to 1 on five measures, then ranked by their
                weighted mean:{" "}
                {COLUMNS.map((col, i) => (
                  <span key={col.key}>
                    {i ? ", " : ""}
                    {col.long[0].toLowerCase() + col.long.slice(1)} (
                    {formatPercent(t.weights[col.key], 0)})
                  </span>
                ))}
                .
              </p>
              <p>
                Performance compares the candidate&apos;s per-90 percentile in the {label} pool
                with {club.name}&apos;s current {label} players, who average{" "}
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
                &ldquo;No data&rdquo; means the measure counts as a neutral 0.5. Each measure
                &ldquo;adds&rdquo; its weighted share; the shares sum to the score.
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
