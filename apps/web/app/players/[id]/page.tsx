import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { connection } from "next/server";
import { type ReactNode, Suspense } from "react";
import { ClubSwitcher } from "@/components/club-switcher";
import { DataSourceNote } from "@/components/data-source-note";
import { PageLoading } from "@/components/page-loading";
import { SimilarPlayers } from "@/components/similar-players";
import { SiteHeader } from "@/components/site-header";
import { AddToShortlist } from "@/components/add-to-shortlist";
import { db } from "@/db";
import { getCurrentUser } from "@/lib/session";
import { listShortlists, memberships } from "@/lib/shortlists";
import { NotAvailable } from "@/components/ui/not-available";
import { PercentileBar } from "@/components/ui/percentile-bar";
import {
  formatDate,
  formatMarketValue,
  formatMarketValueDelta,
  formatMinutes,
  formatNumber,
  formatPer90,
  formatPercent,
} from "@/lib/format";
import { getClubs, getPlayer, getSimilarPlayers } from "@/lib/api";
import { formatSeason } from "@/lib/season";
import {
  POSITION_LABELS,
  POSITION_NAMES,
  type MarketValue,
  type Position,
  type Valuation,
  type ValuationUnavailableReason,
} from "@/lib/types";

export async function generateMetadata({
  params,
}: PageProps<"/players/[id]">): Promise<Metadata> {
  await connection();
  const { id } = await params;
  const player = await getPlayer(id).catch(() => null);
  return { title: player ? `${player.name} · ${player.club.name} · EPL AI Scout` : "EPL AI Scout" };
}

function Fact({ label, children, sub }: { label: string; children: ReactNode; sub?: ReactNode }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{children}</dd>
      {sub ? <dd className="facts__sub">{sub}</dd> : null}
    </div>
  );
}

const NO_ESTIMATE: Record<ValuationUnavailableReason, (season: string) => string> = {
  no_active_model: () => "No valuation model has passed its tests yet, so there's no estimate.",
  under_270_minutes: (season) =>
    `No estimate: the model needs at least 270 league minutes in ${season}, and this player had fewer.`,
  no_completed_season: (season) =>
    `No estimate: the model needs a ${season} Premier League season, and this player didn't play one.`,
  no_market_value: () =>
    "No estimate: there's no Transfermarkt value to compare the model with for this player.",
};

/** The valuation model's stored estimate beside the Transfermarkt value. Every number comes from the API. */
function hasEstimate(v: Valuation): boolean {
  return v.unavailable_reason === null && v.predicted_value_eur !== null;
}

/** "typically 21% off for 38 league forwards", from the model's stored test metrics. */
function TypicalError({ v, poolName }: { v: Valuation; poolName: string }) {
  if (v.typical_error === null || v.typical_error_rows === null) return null;
  return (
    <>
      typically <span className="num">{formatPercent(v.typical_error, 0)}</span> off for{" "}
      <span className="num">{formatNumber(v.typical_error_rows)}</span> league {poolName}
    </>
  );
}

function PredictedValue({
  valuation: v,
  statsOnly: s,
  marketValue,
  position,
}: {
  valuation: Valuation;
  statsOnly: Valuation;
  marketValue: MarketValue | null;
  position: Position;
}) {
  const season = v.feature_season ? formatSeason(v.feature_season) : null;
  const poolName = POSITION_LABELS[position].toLowerCase();
  const headline = hasEstimate(v);
  const statsLine = hasEstimate(s);

  return (
    <section className="panel" data-slot="predicted-value" aria-labelledby="predicted-value-heading">
      <div className="panel-header items-center">
        <h2 id="predicted-value-heading" className="font-semibold">
          Predicted value
        </h2>
        <span className="tag">Estimate</span>
      </div>
      {headline ? (
        // Three across only when the panel is wide enough: full width below md, half width from lg.
        <dl className="facts grid-cols-1 rounded-none border-0 border-b border-border sm:grid-cols-3 md:grid-cols-1 lg:grid-cols-3">
          <Fact label="Transfermarkt" sub={`as of ${formatDate(v.current_valued_on)}`}>
            {formatMarketValue(v.current_value_eur)}
          </Fact>
          <Fact label="Model" sub={`for ${formatDate(v.estimate_for)}`}>
            {formatMarketValue(v.predicted_value_eur)}
          </Fact>
          <Fact label="Gap" sub="model − Transfermarkt">
            {formatMarketValueDelta(v.gap_eur)}
          </Fact>
        </dl>
      ) : (
        <dl className="facts grid-cols-1 rounded-none border-0 border-b border-border">
          <Fact
            label="Transfermarkt"
            sub={marketValue ? `as of ${formatDate(marketValue.valued_on)}` : undefined}
          >
            {marketValue ? formatMarketValue(marketValue.value_eur) : <NotAvailable />}
          </Fact>
        </dl>
      )}
      {statsLine ? (
        <p className="flex flex-wrap items-baseline gap-x-4 gap-y-1 border-b border-border px-4 py-3 text-sm text-fg-muted">
          <span className="eyebrow">Stats only</span>
          <span className="num text-base font-semibold text-fg">
            {formatMarketValue(s.predicted_value_eur)}
          </span>
          <span>
            gap <span className="num font-semibold text-fg">{formatMarketValueDelta(s.gap_eur)}</span>
          </span>
        </p>
      ) : null}
      <div className="flex flex-col gap-2 p-4 text-sm text-fg-muted">
        <p className="text-fg">
          All of these are estimates of market value, not transfer fees. Clubs can pay well above
          or below any of them.
        </p>
        {headline ? (
          <>
            <p>
              The model estimate comes from this player&apos;s {season} league stats, age, position
              and Transfermarkt value a year earlier. It&apos;s for {formatDate(v.estimate_for)}, the
              end of that season, and the Transfermarkt value is from{" "}
              {formatDate(v.current_valued_on)}, so part of the gap can be the time between them. A
              positive gap means the model values the player higher than Transfermarkt.
            </p>
            {v.typical_error !== null ? (
              <p>
                Tested on {season}, a season it wasn&apos;t trained on, the model was{" "}
                <TypicalError v={v} poolName={poolName} />. It tends to overvalue older players
                with low values and undervalue young players whose value is rising fast.
              </p>
            ) : null}
            {statsLine ? (
              <p>
                The stats-only line leaves out last year&apos;s value: it shows what a player with
                this age, position and output usually costs, whatever the market already thinks of
                this player. It&apos;s less accurate
                {s.typical_error !== null ? (
                  <>
                    {" "}
                    (<TypicalError v={s} poolName={poolName} />)
                  </>
                ) : null}
                , so a gap smaller than that share of the value is mostly noise. When both gaps
                point the same way, the signal is stronger.
              </p>
            ) : null}
          </>
        ) : (
          <p>{NO_ESTIMATE[v.unavailable_reason ?? "no_active_model"](season ?? "the last")}</p>
        )}
        {v.model_version ? (
          <p className="text-xs text-fg-subtle">
            Model <code className="font-mono">{v.model_version}</code>
            {statsLine && s.model_version ? (
              <>
                {" "}
                · stats only <code className="font-mono">{s.model_version}</code>
              </>
            ) : null}
          </p>
        ) : null}
      </div>
    </section>
  );
}

export default function PlayerPage({ params }: PageProps<"/players/[id]">) {
  return (
    <Suspense fallback={<PageLoading label="Loading player…" />}>
      <PlayerContent params={params} />
    </Suspense>
  );
}

/** Add this player to one of your shortlists (no need context, so no score snapshot). */
async function PlayerShortlistControl({ playerId, playerName }: { playerId: number; playerName: string }) {
  const returnTo = `/players/${playerId}`;
  const user = await getCurrentUser();
  if (!user) {
    return (
      <Link href={`/sign-in?next=${encodeURIComponent(returnTo)}`} className="link text-xs">
        Sign in to shortlist
      </Link>
    );
  }
  const [lists, onLists] = await Promise.all([
    listShortlists(db, user.id),
    memberships(db, user.id, [playerId]),
  ]);
  return (
    <AddToShortlist
      playerId={playerId}
      playerName={playerName}
      lists={lists.map(({ id, name }) => ({ id, name }))}
      onLists={onLists.get(playerId) ?? []}
      returnTo={returnTo}
    />
  );
}

async function PlayerContent({ params }: Pick<PageProps<"/players/[id]">, "params">) {
  await connection();
  const { id } = await params;
  const [player, clubs, similar] = await Promise.all([
    getPlayer(id),
    getClubs(),
    getSimilarPlayers(id),
  ]);
  if (!player) notFound();

  const { club, totals, percentiles, market_value: marketValue } = player;
  const season = formatSeason(player.season);
  const poolName = POSITION_LABELS[player.position].toLowerCase();
  const moved = player.by_club.length > 1;

  return (
    <>
      <SiteHeader season={player.season}>
        <ClubSwitcher key={club.slug} clubs={clubs} current={club} />
      </SiteHeader>

      <main className="container-page flex-1 py-6 sm:py-10">
        <div className="stack [--stack-gap:1.5rem]">
          <nav aria-label="Breadcrumb" className="text-xs text-fg-muted">
            <Link href="/" className="link-quiet">
              Clubs
            </Link>
            <span aria-hidden="true"> / </span>
            <Link href={`/clubs/${club.slug}`} className="link-quiet">
              {club.name}
            </Link>
            <span aria-hidden="true"> / </span>
            <span className="text-fg">{player.name}</span>
          </nav>

          <header className="flex flex-wrap items-start justify-between gap-3">
            <div className="flex flex-col gap-1">
              <h1 className="text-xl font-semibold sm:text-2xl">{player.name}</h1>
              <p className="cluster text-fg-muted [--cluster-gap:0.5rem]">
                <span className="pos-badge" data-pos={player.position}>
                  {player.position}
                </span>
                <span>
                  {POSITION_NAMES[player.position]} ·{" "}
                  <Link href={`/clubs/${club.slug}`} className="link">
                    {club.name}
                  </Link>
                </span>
              </p>
            </div>
            <PlayerShortlistControl playerId={player.id} playerName={player.name} />
          </header>

          <dl className="facts grid-cols-2 sm:grid-cols-3 lg:grid-cols-6">
            <Fact label="Club" sub={club.city}>
              <Link
                href={`/clubs/${club.slug}`}
                className="link-quiet block truncate"
                title={club.name}
              >
                {club.name}
              </Link>
            </Fact>
            <Fact label="Position">
              <span className="flex items-center gap-2">
                <span className="pos-badge" data-pos={player.position}>
                  {player.position}
                </span>
                {POSITION_NAMES[player.position]}
              </span>
            </Fact>
            <Fact label="Age">
              {player.age === null ? <NotAvailable /> : formatNumber(player.age)}
            </Fact>
            <Fact label="League minutes" sub={`${formatNumber(totals.appearances)} appearances`}>
              {formatMinutes(totals.minutes)}
            </Fact>
            {/* Not loaded for the profile yet. Shown as unavailable, never estimated. */}
            <Fact label="Contract expires">
              <NotAvailable />
            </Fact>
            <Fact
              label="Market value"
              sub={marketValue ? `Transfermarkt, ${formatDate(marketValue.valued_on)}` : undefined}
            >
              {marketValue ? formatMarketValue(marketValue.value_eur) : <NotAvailable />}
            </Fact>
          </dl>

          {/* Same columns as the "League" group in the squad table. */}
          <section className="panel" aria-labelledby="league-heading">
            <div className="panel-header items-center">
              <h2 id="league-heading" className="font-semibold">
                League {season}
              </h2>
              <p className="text-xs text-fg-muted">
                {moved ? `Season totals across ${player.by_club.length} clubs` : "Season totals"}
              </p>
            </div>
            <dl
              className={`facts grid-cols-2 rounded-none border-0 sm:grid-cols-4 ${moved ? "border-b border-border" : "rounded-t-none"}`}
            >
              <Fact label="Appearances">{formatNumber(totals.appearances)}</Fact>
              <Fact label="Minutes">{formatMinutes(totals.minutes)}</Fact>
              <Fact label="Goals">{formatNumber(totals.goals)}</Fact>
              <Fact label="Assists">{formatNumber(totals.assists)}</Fact>
            </dl>
            {moved ? (
              <div className="table-scroll rounded-t-none border-0">
                <table className="data-table">
                  <caption className="sr-only">League figures by club this season</caption>
                  <thead>
                    <tr>
                      <th scope="col">Club</th>
                      <th scope="col" className="num">
                        Apps
                      </th>
                      <th scope="col" className="num">
                        Mins
                      </th>
                      <th scope="col" className="num">
                        Gls
                      </th>
                      <th scope="col" className="num">
                        Ast
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {player.by_club.map((row) => (
                      <tr key={row.club.slug}>
                        <th scope="row" className="font-medium">
                          <span className="flex items-center gap-2">
                            <Link href={`/clubs/${row.club.slug}`} className="link-quiet">
                              {row.club.name}
                            </Link>
                            <span className="tag">{row.is_current_club ? "Now" : "Left"}</span>
                          </span>
                        </th>
                        <td className="num">{formatNumber(row.appearances)}</td>
                        <td className="num">{formatMinutes(row.minutes)}</td>
                        <td className="num">{formatNumber(row.goals)}</td>
                        <td className="num">{formatNumber(row.assists)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : null}
          </section>

          <section className="panel" aria-labelledby="percentiles-heading">
            <div className="panel-header flex-wrap items-center">
              <h2 id="percentiles-heading" className="font-semibold">
                Per 90 percentiles
              </h2>
              <p className="text-xs text-fg-muted">
                vs {formatNumber(percentiles.pool_size)} league {poolName} ·{" "}
                {formatNumber(percentiles.min_minutes)}+ mins · {season}
              </p>
            </div>
            <div className="p-4">
              {percentiles.rows ? (
                <div className="chart-block">
                  <div className="pct-list">
                    {percentiles.rows.map((row) => (
                      <PercentileBar
                        key={row.key}
                        label={row.label}
                        percentile={row.percentile}
                        raw={formatPer90(row.per90)}
                      />
                    ))}
                  </div>
                  <div className="chart-note flex flex-col gap-2">
                    <p>
                      Each bar ranks this player&apos;s rate per 90 minutes against the{" "}
                      {formatNumber(percentiles.pool_size)} Premier League {poolName} with at least{" "}
                      {formatNumber(percentiles.min_minutes)} league minutes this season. Other
                      positions are left out.
                    </p>
                    <p>
                      The number on the right is the percentile: 80 means a better rate than 80% of
                      that group. The tick marks the median. The small figure beside each stat is
                      the raw per-90 rate, from {formatMinutes(totals.minutes)} minutes.
                    </p>
                    {percentiles.rows.some((row) => !row.higher_is_better) ? (
                      <p>
                        For xG conceded, lower is better, so conceding less ranks higher.
                      </p>
                    ) : null}
                  </div>
                </div>
              ) : (
                <p className="max-w-2xl text-fg-muted">
                  Not enough minutes to compare. {player.name} has played{" "}
                  {formatMinutes(totals.minutes)} league minutes; percentiles need at least{" "}
                  {formatNumber(percentiles.min_minutes)}, because rates over a few appearances
                  swing too much to rank fairly.
                </p>
              )}
            </div>
          </section>

          <div className="grid gap-4 md:grid-cols-2">
            <PredictedValue
              valuation={player.valuation}
              statsOnly={player.valuation_stats_only}
              marketValue={marketValue}
              position={player.position}
            />
            <SimilarPlayers data={similar} name={player.name} position={player.position} />
          </div>

          <DataSourceNote />
        </div>
      </main>
    </>
  );
}
