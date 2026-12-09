import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { connection } from "next/server";
import { Suspense } from "react";
import { AddToShortlist } from "@/components/add-to-shortlist";
import { ClubSwitcher } from "@/components/club-switcher";
import { DataSourceNote } from "@/components/data-source-note";
import { ArchetypeValue } from "@/components/player-archetype";
import { PageLoading } from "@/components/page-loading";
import { SiteHeader } from "@/components/site-header";
import { NotAvailable } from "@/components/ui/not-available";
import { Severity } from "@/components/ui/severity";
import { columnsFor, TargetComponents } from "@/components/target-components";
import { db } from "@/db";
import { formatDate, formatMinutes, formatNumber, formatPercent } from "@/lib/format";
import { getCurrentUser } from "@/lib/session";
import { listShortlists, memberships } from "@/lib/shortlists";
import { getClubs, getClubTargets } from "@/lib/api";
import type { ArchetypeMissing, PlayerArchetype, Target } from "@/lib/types";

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

type Shortlisting =
  | { signedIn: false; signInHref: string }
  | {
      signedIn: true;
      lists: { id: string; name: string }[];
      onLists: Map<number, string[]>;
      need: { club: string; slot: string };
      returnTo: string;
    };

function CandidateCard({
  target: r,
  weights,
  shortlisting,
  archetype,
  archetypeMissing,
}: {
  target: Target;
  weights: Record<string, number>;
  shortlisting: Shortlisting;
  archetype: PlayerArchetype | undefined;
  archetypeMissing: ArchetypeMissing | undefined;
}) {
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
                <span aria-hidden="true">·</span>
                <span>
                  Archetype: <ArchetypeValue archetype={archetype} missing={archetypeMissing} />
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
            {shortlisting.signedIn ? (
              <AddToShortlist
                playerId={r.player_id}
                playerName={r.name}
                need={shortlisting.need}
                lists={shortlisting.lists}
                onLists={shortlisting.onLists.get(r.player_id) ?? []}
                returnTo={shortlisting.returnTo}
              />
            ) : null}
            {shortlisting.signedIn ? (
              <Link
                href={`/clubs/${shortlisting.need.club}/needs/${shortlisting.need.slot}/report/${r.player_id}`}
                className="link text-xs"
              >
                Scouting report
              </Link>
            ) : (
              <Link href={shortlisting.signInHref} className="link text-xs">
                Sign in to shortlist
              </Link>
            )}
          </div>
        </div>
        <TargetComponents components={r.components} weights={weights} />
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
  const returnTo = `/clubs/${slug}/needs/${t.slot}`;
  const user = await getCurrentUser();
  const shortlisting: Shortlisting = user
    ? {
        signedIn: true,
        lists: (await listShortlists(db, user.id)).map(({ id, name }) => ({ id, name })),
        onLists: await memberships(db, user.id, t.candidates.map((c) => c.player_id)),
        need: { club: t.club.slug, slot: t.slot },
        returnTo,
      }
    : { signedIn: false, signInHref: `/sign-in?next=${encodeURIComponent(returnTo)}` };
  const succeeds = t.successful_players.players as {
    player_id: number;
    name: string;
    main_slot: string;
    performance: number;
  }[];
  const excluded = Object.entries(t.excluded);
  const archetypes = t.archetypes ?? { fit_id: null, players: {}, missing: {} };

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
                  <CandidateCard
                    key={r.player_id}
                    target={r}
                    weights={t.weights}
                    shortlisting={shortlisting}
                    archetype={archetypes.players[r.player_id]}
                    archetypeMissing={archetypes.missing[r.player_id]}
                  />
                ))}
              </ol>
            </section>

            <div className="chart-note flex flex-col gap-2">
              <p>
                Each candidate is scored from 0 to 1 on{" "}
                {columnsFor(t.weights).length === 5 ? "five" : "six"} measures, then ranked by
                their weighted mean:{" "}
                {columnsFor(t.weights).map((col, i) => (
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
                {archetypes.fit_id === null ? (
                  <>Playstyle archetypes aren&apos;t available yet.</>
                ) : (
                  <>
                    The archetype is the group of league players with the closest playing style
                    in the same position group.{" "}
                    {"tactical_fit" in t.weights
                      ? "Tactical fit scores how much of the club's minutes from players it does well with come from the candidate's archetype."
                      : "It's shown for reference and doesn't change the score."}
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
