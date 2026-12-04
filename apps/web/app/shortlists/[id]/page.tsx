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
import { TargetComponents } from "@/components/target-components";
import { db } from "@/db";
import { getPlayer } from "@/lib/api";
import { formatDate, formatNumber } from "@/lib/format";
import { requireUser } from "@/lib/session";
import { getShortlist, type ShortlistEntry } from "@/lib/shortlists";
import { POSITION_NAMES, type PlayerProfile } from "@/lib/types";

// Generic on purpose: the list's name is only shown once ownership is checked.
export const metadata: Metadata = { title: "Shortlist · EPL AI Scout" };

export default function ShortlistPage({ params }: PageProps<"/shortlists/[id]">) {
  return (
    <Suspense fallback={<PageLoading label="Loading shortlist…" />}>
      <ShortlistContent params={params} />
    </Suspense>
  );
}

function EntryCard({ entry, player }: { entry: ShortlistEntry; player: PlayerProfile | null }) {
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

        {s ? (
          <>
            <div className="flex flex-col gap-1 px-4 py-3 text-sm">
              <p>
                Ranked{" "}
                <span className="num font-semibold">#{formatNumber(s.rank)}</span> of{" "}
                <span className="num">{formatNumber(s.candidates_total)}</span> for{" "}
                <Link href={`/clubs/${s.club.slug}/needs/${s.slot}`} className="link">
                  {s.club.name}&apos;s {s.label.toLowerCase()} need
                </Link>
                , score <span className="num font-semibold">{formatNumber(s.score, 2)}</span>.
              </p>
              {s.ranking_note ? <p className="text-xs text-fg-muted">{s.ranking_note}</p> : null}
              <p className="text-xs text-fg-subtle">
                Saved when added: ranking as of {formatDate(s.as_of)}, rules version{" "}
                <code className="font-mono">{s.config_version}</code>. Today&apos;s ranking may differ.
              </p>
            </div>
            <TargetComponents components={s.components} weights={s.weights} />
          </>
        ) : (
          <p className="px-4 py-3 text-xs text-fg-muted">
            Added from the player&apos;s page, so no ranking was saved.
          </p>
        )}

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
  const players = await Promise.all(list.entries.map((e) => getPlayer(String(e.playerId))));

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
                  <EntryCard key={entry.id} entry={entry} player={players[i]} />
                ))}
              </ol>
            ) : (
              <p className="text-fg-muted">
                No players yet. Open a club&apos;s{" "}
                <Link href="/" className="link">
                  squad needs
                </Link>{" "}
                and use &ldquo;Add to shortlist&rdquo; on a ranked target.
              </p>
            )}
          </div>
        </div>
      </main>
    </>
  );
}
