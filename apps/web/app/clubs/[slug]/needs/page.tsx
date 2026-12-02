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
import { formatDate, formatNumber, formatPercent, MISSING } from "@/lib/format";
import { getClubNeeds, getClubs } from "@/lib/api";
import type { Need } from "@/lib/types";

const COMPONENT_LABELS: Record<keyof Need["components"], string> = {
  depth: "Depth",
  age: "Age",
  concentration: "Minutes concentration",
  contract: "Contracts",
  incumbent_quality: "Incumbent level",
};

export async function generateMetadata({
  params,
}: PageProps<"/clubs/[slug]/needs">): Promise<Metadata> {
  await connection();
  const { slug } = await params;
  const needs = await getClubNeeds(slug).catch(() => null);
  return { title: needs ? `${needs.club.name} squad needs · EPL AI Scout` : "EPL AI Scout" };
}

export default function NeedsPage({ params }: PageProps<"/clubs/[slug]/needs">) {
  return (
    <Suspense fallback={<PageLoading label="Loading squad needs…" />}>
      <NeedsContent params={params} />
    </Suspense>
  );
}

function NeedPanel({ need, slug }: { need: Need; slug: string }) {
  const headingId = `need-${need.slot}`;
  const components = Object.entries(need.components) as [
    keyof Need["components"],
    Need["components"][keyof Need["components"]],
  ][];
  return (
    <details className="panel group" open={need.severity !== "none"}>
      <summary
        className="panel-header cursor-pointer list-none items-center [&::-webkit-details-marker]:hidden"
        aria-describedby={`${headingId}-score`}
      >
        <span className="flex min-w-0 items-center gap-3">
          <span className="num w-5 text-fg-subtle">{formatNumber(need.rank)}</span>
          <h2 id={headingId} className="font-semibold">
            {need.label}
          </h2>
          <Severity value={need.severity} />
        </span>
        <span id={`${headingId}-score`} className="text-xs text-fg-muted">
          Need score <span className="num font-semibold text-fg">{formatNumber(need.score, 2)}</span>
        </span>
      </summary>
      <div className="flex flex-col gap-4 p-4">
        <ul className="flex list-disc flex-col gap-1.5 pl-5 text-sm">
          {need.findings.map((f) => (
            <li key={f}>{f}</li>
          ))}
        </ul>
        <div className="table-scroll">
          <table className="data-table">
            <caption className="sr-only">
              How the {need.label.toLowerCase()} need score is made up
            </caption>
            <thead>
              <tr>
                <th scope="col">Component</th>
                <th scope="col" className="num" title="0 = no need, 1 = greatest need">
                  Score
                </th>
                <th scope="col" className="num">
                  Weight
                </th>
              </tr>
            </thead>
            <tbody>
              {components.map(([key, c]) => (
                <tr key={key}>
                  <th scope="row" className="font-medium">
                    {COMPONENT_LABELS[key]}
                    {c.missing ? (
                      <span className="tag ml-2" title={c.missing}>
                        No data: scored neutral
                      </span>
                    ) : null}
                  </th>
                  <td className="num">{c.score === null ? MISSING : formatNumber(c.score, 2)}</td>
                  <td className="num">{formatPercent(c.weight, 0)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p>
          <Link href={`/clubs/${slug}/needs/${need.slot}`} className="link text-sm font-medium">
            Ranked {need.label.toLowerCase()} targets →
          </Link>
        </p>
      </div>
    </details>
  );
}

async function NeedsContent({ params }: Pick<PageProps<"/clubs/[slug]/needs">, "params">) {
  await connection();
  const { slug } = await params;
  const [needs, clubs] = await Promise.all([getClubNeeds(slug), getClubs()]);
  if (!needs) notFound();
  const club = clubs.find((c) => c.slug === slug);
  if (!club) notFound();
  const unslotted = Object.entries(needs.unslotted);

  return (
    <>
      <SiteHeader season={needs.season}>
        <ClubSwitcher key={club.slug} clubs={clubs} current={club} suffix="/needs" />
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
            <span className="text-fg">Squad needs</span>
          </nav>

          <header className="flex flex-col gap-1">
            <h1 className="text-xl font-semibold sm:text-2xl">{club.name} squad needs</h1>
            <p className="text-fg-muted">
              Each position slot, most needed first, as of {formatDate(needs.as_of)}.
            </p>
          </header>

          <div className="chart-block">
            <div className="flex flex-col gap-3">
              {needs.needs.map((need) => (
                <NeedPanel key={need.slot} need={need} slug={slug} />
              ))}
            </div>
            <div className="chart-note flex flex-col gap-2">
              <p>
                Each slot is scored from five measures, each from 0 (no need) to 1 (greatest
                need): depth of cover, how many minutes go to players 31 or older (34 for
                goalkeepers), how much one player holds the slot&apos;s minutes compared with other
                clubs, contracts ending within 12 months, and how the current players rank per 90
                in their position.
              </p>
              <p>
                The need score is their weighted mean. A measure with no data counts as a neutral
                0.5 and is marked. Slots with no need are collapsed; open them to see the numbers.
              </p>
              <p>
                Positions come from Transfermarkt (fetched{" "}
                {needs.inputs.positions_captured_on ? (
                  formatDate(needs.inputs.positions_captured_on)
                ) : (
                  <NotAvailable />
                )}
                ), contracts from the same profiles, and stats from Fantasy Premier League.
                {unslotted.length ? (
                  <>
                    {" "}
                    Players without a detailed position aren&apos;t counted in any slot:{" "}
                    {unslotted
                      .map(([group, n]) => `${formatNumber(n)} ${group}`)
                      .join(", ")}
                    .
                  </>
                ) : null}
              </p>
              <p className="text-xs text-fg-subtle">
                Rules version <code className="font-mono">{needs.config_version}</code>
              </p>
            </div>
          </div>

          <DataSourceNote />
        </div>
      </main>
    </>
  );
}
