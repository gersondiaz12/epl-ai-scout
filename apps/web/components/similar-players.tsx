import Link from "next/link";
import { ArchetypeLine } from "@/components/player-archetype";
import { NotAvailable } from "@/components/ui/not-available";
import { formatMinutes, formatNumber } from "@/lib/format";
import { formatSeason } from "@/lib/season";
import { POSITION_LABELS, type Position, type SimilarPlayers as SimilarData } from "@/lib/types";

const UNAVAILABLE: Record<NonNullable<SimilarData["unavailable_reason"]>, string> = {
  no_build: "Style comparisons haven't been built yet.",
  goalkeeper:
    "Not available for goalkeepers. Every keeper stat we have mostly reflects the defence in front of them, and shot-stopping data isn't available.",
  under_min_minutes: "",
};

/**
 * The players nearest in style, from GET /players/{id}/similar. Order, scores
 * and minutes all come from the API; nothing is computed here.
 */
export function SimilarPlayers({
  data,
  name,
  position,
}: {
  data: SimilarData | null;
  name: string;
  position: Position;
}) {
  const poolName = POSITION_LABELS[position].toLowerCase();
  const window = data?.window_seasons.map(formatSeason).join(" and ") ?? "";

  let empty: string | null = null;
  if (!data) empty = "Style comparisons aren't available for this player.";
  else if (data.unavailable_reason === "under_min_minutes")
    empty = `Not enough minutes to compare. Style is measured over ${window}, and needs at least ${formatMinutes(data.min_minutes)} league minutes in that time.`;
  else if (data.unavailable_reason) empty = UNAVAILABLE[data.unavailable_reason];
  else if (data.players.length === 0) empty = `No other league ${poolName} to compare with yet.`;

  return (
    <section className="panel" data-slot="similar-players" aria-labelledby="similar-heading">
      <div className="panel-header flex-wrap items-center">
        <h2 id="similar-heading" className="font-semibold">
          Similar players
        </h2>
        {data && !empty ? (
          <p className="text-xs text-fg-muted">
            vs {formatNumber(data.pool_size)} league {poolName} · {window}
          </p>
        ) : null}
      </div>
      {empty || !data ? (
        <p className="max-w-2xl p-4 text-fg-muted">{empty}</p>
      ) : (
        <>
          <div className="border-b border-border px-4 py-3">
            <ArchetypeLine
              archetype={data.archetype}
              missing={data.archetype_missing}
              poolName={poolName.replace(/s$/, "")}
            />
          </div>
          <div className="table-scroll rounded-t-none border-0 border-b border-border">
            <table className="data-table">
              <caption className="sr-only">
                The {formatNumber(data.players.length)} league {poolName} whose playing style is
                closest to {name}&apos;s, most similar first.
              </caption>
              <thead>
                <tr>
                  <th scope="col">Player</th>
                  <th scope="col">Club</th>
                  <th scope="col" className="num">
                    Age
                  </th>
                  <th scope="col" className="num" title={`League minutes, ${window}`}>
                    Mins
                  </th>
                  <th scope="col" className="num" title="Similarity, 0–100">
                    Similarity
                  </th>
                </tr>
              </thead>
              <tbody>
                {data.players.map((p) => (
                  <tr key={p.player_id}>
                    <th scope="row" className="font-medium">
                      <Link
                        href={`/players/${p.player_id}`}
                        className="link-quiet block max-w-[9.5rem] truncate sm:max-w-none"
                        title={p.name}
                      >
                        {p.name}
                      </Link>
                    </th>
                    <td>
                      <Link
                        href={`/clubs/${p.club.slug}`}
                        className="link-quiet"
                        title={p.club.name}
                      >
                        {p.club.short_name}
                      </Link>
                    </td>
                    <td className="num">{p.age === null ? <NotAvailable /> : formatNumber(p.age)}</td>
                    <td className="num">{formatMinutes(p.style.minutes_window)}</td>
                    <td className="num font-semibold">{formatNumber(p.similarity)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="flex flex-col gap-2 p-4 text-sm text-fg-muted">
            <p>
              Style compares rates per 90 minutes for xG, xA, tackles, clearances, blocks and
              interceptions, and recoveries, over {window}. Each rate is compared only with other
              league {poolName}, so a defender is never judged on a striker&apos;s shooting.
              {position === "FWD"
                ? " For forwards, clearances, blocks and interceptions are left out: they're mostly set-piece clearances."
                : null}
            </p>
            <p>
              Similarity is the share of the {formatNumber(data.pool_size)} other {poolName} whose
              style is further from {name}&apos;s: 100 means no one is closer. It describes
              how they play, not how good they are. Minutes cover both seasons; players need at
              least {formatMinutes(data.min_minutes)} to be compared.
            </p>
            <p>
              The archetype is the group of league {poolName} whose style is closest to{" "}
              {name}&apos;s, named after what that group does most or least. It describes a playing
              style, not quality.
            </p>
          </div>
        </>
      )}
    </section>
  );
}
