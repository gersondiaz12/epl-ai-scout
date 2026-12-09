import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { AccountNav } from "@/components/account-nav";
import { PageLoading } from "@/components/page-loading";
import {
  DeleteShortlistForm,
  NoteEditor,
  RemoveEntryForm,
  RenameShortlistForm,
} from "@/components/shortlist-forms";
import { SiteHeader } from "@/components/site-header";
import { ComponentComparison, TargetComponents } from "@/components/target-components";
import { db } from "@/db";
import { getClubTargets, getPlayer } from "@/lib/api";
import { getMySavedReports } from "@/lib/api-auth";
import { formatDate, formatNumber } from "@/lib/format";
import { requireUser } from "@/lib/session";
import { CURRENT_RANK_LIMIT, rankNow, type RankNow } from "@/lib/shortlist-snapshot";
import { getShortlist, type ShortlistEntry } from "@/lib/shortlists";
import {
  POSITION_NAMES,
  type ClubTargets,
  type PlayerProfile,
  type SavedReport,
  type ShortlistSnapshot,
} from "@/lib/types";

// Generic on purpose: the list's name is only shown once ownership is checked.
export const metadata: Metadata = { title: "Shortlist · EPL AI Scout" };

export default function ShortlistPage({ params }: PageProps<"/shortlists/[id]">) {
  return (
    <Suspense fallback={<PageLoading label="Loading shortlist…" />}>
      <ShortlistContent params={params} />
    </Suspense>
  );
}

/** Rank and score: as saved when added, beside today's from the API. */
function RankComparison({ snapshot: s, now }: { snapshot: ShortlistSnapshot; now: RankNow }) {
  const rulesChanged = "config_version" in now && now.config_version !== s.config_version;
  return (
    <div className="flex flex-col gap-3 px-4 py-3 text-sm">
      <p>
        From{" "}
        <Link href={`/clubs/${s.club.slug}/needs/${s.slot}`} className="link">
          {s.club.name}&apos;s {s.label.toLowerCase()} need
        </Link>
        .
      </p>
      <dl className="grid gap-3 sm:grid-cols-2">
        <div className="flex flex-col gap-0.5">
          <dt className="text-xs text-fg-muted">When added · ranking of {formatDate(s.as_of)}</dt>
          <dd>
            <span className="num font-semibold">#{formatNumber(s.rank)}</span> of{" "}
            <span className="num">{formatNumber(s.candidates_total)}</span> · score{" "}
            <span className="num font-semibold">{formatNumber(s.score, 2)}</span>
          </dd>
        </div>
        <div className="flex flex-col gap-0.5">
          <dt className="text-xs text-fg-muted">
            Today{now.status !== "unavailable" ? ` · ranking of ${formatDate(now.as_of)}` : ""}
          </dt>
          <dd className="flex flex-wrap items-center gap-x-2 gap-y-1">
            {now.status === "same" || now.status === "changed" ? (
              <>
                <span>
                  <span className="num font-semibold">#{formatNumber(now.rank)}</span> of{" "}
                  <span className="num">{formatNumber(now.candidates_total)}</span> · score{" "}
                  <span className="num font-semibold">{formatNumber(now.score, 2)}</span>
                </span>
                {now.status === "changed" ? (
                  <span className="tag" data-tone="changed">
                    Rank changed
                  </span>
                ) : (
                  <span className="tag">Same rank</span>
                )}
              </>
            ) : now.status === "outside" ? (
              <>
                <span>
                  Outside the top <span className="num">{formatNumber(CURRENT_RANK_LIMIT)}</span> of{" "}
                  <span className="num">{formatNumber(now.candidates_total)}</span>
                </span>
                <span className="tag" data-tone="changed">
                  Rank changed
                </span>
              </>
            ) : now.status === "unranked" ? (
              <>
                <span>Not ranked for this need</span>
                <span className="tag" data-tone="changed">
                  No longer ranked
                </span>
              </>
            ) : (
              <span className="text-fg-muted">Current ranking not available</span>
            )}
          </dd>
        </div>
      </dl>
      {s.ranking_note ? (
        <p className="text-xs text-fg-muted">When added: {s.ranking_note}</p>
      ) : null}
      <p className="text-xs text-fg-subtle">
        Saved with rules version <code className="font-mono">{s.config_version}</code>
        {rulesChanged ? (
          <>
            ; today&apos;s ranking uses <code className="font-mono">{now.config_version}</code>, so
            weights or inputs may differ
          </>
        ) : null}
        .
      </p>
    </div>
  );
}

const TODAY_MISSING: Partial<Record<RankNow["status"], string>> = {
  outside: `Outside the top ${CURRENT_RANK_LIMIT}`,
  unranked: "Not ranked",
  unavailable: "Not available",
};

/**
 * Links to the scout's own checked reports on this player: the one for the
 * need they were added from first, then any other need. Null when the report
 * service couldn't be read.
 */
function SavedReports({ entry, reports }: { entry: ShortlistEntry; reports: SavedReport[] | null }) {
  const needHref =
    entry.clubSlug && entry.slot
      ? `/clubs/${entry.clubSlug}/needs/${entry.slot}/report/${entry.playerId}`
      : null;
  const fromNeed = (r: SavedReport) => r.subject.club_slug === entry.clubSlug && r.subject.slot === entry.slot;
  const sorted = reports ? [...reports.filter(fromNeed), ...reports.filter((r) => !fromNeed(r))] : null;
  return (
    <div className="flex flex-col gap-1 border-t border-border px-4 py-3 text-sm">
      <h4 className="eyebrow">Scouting report</h4>
      {sorted === null ? (
        <p className="text-xs text-fg-muted">Saved reports aren&apos;t available right now.</p>
      ) : sorted.length ? (
        <ul className="flex flex-col gap-1">
          {sorted.map((r) => (
            <li key={r.report_id} className="flex flex-wrap items-baseline gap-x-2">
              <Link href={`/reports/${r.report_id}`} className="link">
                {r.subject.club_name} {r.subject.need_label.toLowerCase()} report
              </Link>
              <span className="text-xs text-fg-muted">
                written {formatDate(r.generated_at)} · ranking of {formatDate(r.as_of)}
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-xs text-fg-muted">
          You haven&apos;t saved a report on this player.
          {needHref ? (
            <>
              {" "}
              <Link href={needHref} className="link">
                Write one for this need
              </Link>
            </>
          ) : null}
        </p>
      )}
    </div>
  );
}

function EntryCard({
  entry,
  player,
  now,
  reports,
}: {
  entry: ShortlistEntry;
  player: PlayerProfile | null;
  now: RankNow | null;
  reports: SavedReport[] | null;
}) {
  const s = entry.snapshot;
  // The live API name first; if the API no longer has the player, the name the ranking listed.
  const name = player?.name ?? s?.player.name ?? `Player ${entry.playerId}`;
  const headingId = `entry-${entry.id}`;
  return (
    <li>
      <article className="panel" aria-labelledby={headingId}>
        <div className="panel-header flex-wrap items-start">
          <div className="flex min-w-0 flex-col gap-1">
            <h3 id={headingId} className="font-semibold">
              {player ? (
                <Link href={`/players/${player.id}`} className="link-quiet">
                  {name}
                </Link>
              ) : (
                name
              )}
            </h3>
            <p className="cluster text-xs text-fg-muted [--cluster-gap:0.375rem]">
              {player ? (
                <>
                  <Link href={`/clubs/${player.club.slug}`} className="link-quiet">
                    {player.club.name}
                  </Link>
                  <span aria-hidden="true">·</span>
                  <span>{POSITION_NAMES[player.position]}</span>
                </>
              ) : (
                <span>Not in the current data (player {entry.playerId}).</span>
              )}
              <span aria-hidden="true">·</span>
              <span>Added {formatDate(entry.addedAt.toISOString())}</span>
            </p>
          </div>
          <RemoveEntryForm entryId={entry.id} playerName={name} />
        </div>

        {s && now ? (
          <>
            <RankComparison snapshot={s} now={now} />
            <ComponentComparison
              added={s}
              today={now.status === "same" || now.status === "changed" ? now : null}
              todayMissing={TODAY_MISSING[now.status] ?? ""}
            />
            <details className="border-t border-border">
              <summary className="cursor-pointer px-4 py-2 text-xs text-fg-muted hover:text-fg">
                Why: each measure&apos;s reason, as saved
              </summary>
              <TargetComponents components={s.components} weights={s.weights} />
            </details>
          </>
        ) : (
          <p className="px-4 py-3 text-xs text-fg-muted">
            Added from the player&apos;s page, so no ranking was saved.
          </p>
        )}

        <SavedReports entry={entry} reports={reports} />

        <div className="border-t border-border p-4">
          <NoteEditor entryId={entry.id} note={entry.note} />
        </div>
      </article>
    </li>
  );
}

async function ShortlistContent({ params }: Pick<PageProps<"/shortlists/[id]">, "params">) {
  const { id } = await params;
  const user = await requireUser(`/shortlists/${id}`);
  // Scoped to this user: someone else's list is not found, exactly like a missing one.
  const list = await getShortlist(db, user.id, id);
  if (!list) notFound();
  // Today's ranking for each need the entries came from, read once per need.
  const needs = [...new Set(list.entries.flatMap((e) => (e.snapshot ? [`${e.clubSlug}/${e.slot}`] : [])))];
  const [players, rankings, saved] = await Promise.all([
    Promise.all(list.entries.map((e) => getPlayer(String(e.playerId)))),
    Promise.all(
      needs.map(async (key) => {
        const [club, slot] = key.split("/");
        return [key, await getClubTargets(club, slot, CURRENT_RANK_LIMIT)] as const;
      }),
    ).then((pairs) => new Map<string, ClubTargets | null>(pairs)),
    // Only this scout's own checked reports (FastAPI scopes them to the JWT's sub).
    list.entries.length ? getMySavedReports().catch(() => null) : Promise.resolve([]),
  ]);
  const reportsFor = (e: ShortlistEntry) =>
    saved ? saved.filter((r) => r.subject.player_id === e.playerId) : null;
  const nowFor = (e: ShortlistEntry) =>
    e.snapshot ? rankNow(e.snapshot, rankings.get(`${e.clubSlug}/${e.slot}`) ?? null) : null;

  return (
    <>
      <SiteHeader current="shortlists" />
      <main className="container-page flex-1 py-6 sm:py-10">
        <div className="layout-sidebar">
          <AccountNav current="shortlists" role={user.role} />
          <div className="stack [--stack-gap:1.5rem]">
            <nav aria-label="Breadcrumb" className="text-xs text-fg-muted">
              <Link href="/shortlists" className="link-quiet">
                Shortlists
              </Link>
              <span aria-hidden="true"> / </span>
              <span className="text-fg">{list.name}</span>
            </nav>

            <header className="flex flex-col gap-3">
              <div className="flex flex-col gap-1">
                <h1 className="text-xl font-semibold break-words sm:text-2xl">{list.name}</h1>
                <p className="text-fg-muted">
                  <span className="num">{formatNumber(list.entries.length)}</span>{" "}
                  {list.entries.length === 1 ? "player" : "players"} · created{" "}
                  {formatDate(list.createdAt.toISOString())}
                </p>
              </div>
              <div className="flex flex-wrap items-start gap-2">
                <RenameShortlistForm id={list.id} name={list.name} />
                <DeleteShortlistForm id={list.id} name={list.name} players={list.entries.length} />
              </div>
            </header>

            {list.entries.length ? (
              <ol className="flex flex-col gap-3">
                {list.entries.map((entry, i) => (
                  <EntryCard
                    key={entry.id}
                    entry={entry}
                    player={players[i]}
                    now={nowFor(entry)}
                    reports={reportsFor(entry)}
                  />
                ))}
              </ol>
            ) : (
              <section className="panel" aria-labelledby="empty-list">
                <div className="flex flex-col gap-2 px-4 py-6">
                  <h2 id="empty-list" className="font-semibold">
                    No players on this list yet
                  </h2>
                  <ul className="flex list-disc flex-col gap-1 pl-5 text-fg-muted">
                    <li>
                      From a club&apos;s{" "}
                      <Link href="/" className="link">
                        squad needs
                      </Link>
                      : open a need and use &ldquo;Add to shortlist&rdquo; on a ranked target. Their
                      rank and component scores are saved with them.
                    </li>
                    <li>
                      From a player&apos;s page:{" "}
                      <Link href="/players" className="link">
                        find a player
                      </Link>{" "}
                      and use &ldquo;Add to shortlist&rdquo; next to their name.
                    </li>
                  </ul>
                </div>
              </section>
            )}
          </div>
        </div>
      </main>
    </>
  );
}
