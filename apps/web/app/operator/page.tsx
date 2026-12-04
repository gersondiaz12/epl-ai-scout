import type { Metadata } from "next";
import { Suspense } from "react";
import { AccountNav } from "@/components/account-nav";
import { PageLoading } from "@/components/page-loading";
import { SiteHeader } from "@/components/site-header";
import { getOperatorStatus } from "@/lib/api-auth";
import { formatDate, MISSING } from "@/lib/format";
import { requireOperator } from "@/lib/session";
import { refreshFootballCache } from "./actions";

// No page title of its own: scouts get a 404 here, and the tab title
// shouldn't say the page exists.
export const metadata: Metadata = { title: "EPL AI Scout" };

export default function OperatorPage() {
  return (
    <Suspense fallback={<PageLoading label="Loading data status…" />}>
      <OperatorContent />
    </Suspense>
  );
}

async function OperatorContent() {
  const user = await requireOperator("/operator"); // 404 for scouts
  // FastAPI checks the operator role again, from the JWT.
  const status = await getOperatorStatus();

  return (
    <>
      <SiteHeader season={status.current_season ?? undefined} />
      <main className="container-page flex-1 py-6 sm:py-10">
        <div className="layout-sidebar">
          <AccountNav current="operator" role={user.role} />
          <div className="stack [--stack-gap:1.5rem]">
            <header className="flex flex-col gap-1">
              <h1 className="text-xl font-semibold sm:text-2xl">Operator</h1>
              <p className="text-fg-muted">How current the stored data is.</p>
            </header>

            <section className="panel" aria-labelledby="snapshots-heading">
              <div className="panel-header">
                <h2 id="snapshots-heading" className="font-semibold">
                  Latest source snapshots
                </h2>
              </div>
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th scope="col">Source</th>
                      <th scope="col">Dataset</th>
                      <th scope="col">Data through</th>
                      <th scope="col">Retrieved</th>
                      <th scope="col">Version</th>
                    </tr>
                  </thead>
                  <tbody>
                    {status.snapshots.length ? (
                      status.snapshots.map((s) => (
                        <tr key={`${s.source}/${s.dataset}`}>
                          <th scope="row" className="font-medium">
                            {s.source}
                          </th>
                          <td>{s.dataset}</td>
                          <td>{formatDate(s.data_through)}</td>
                          <td>{formatDate(s.retrieved_at)}</td>
                          <td>
                            <code className="font-mono text-xs">{s.version.slice(0, 12)}</code>
                          </td>
                        </tr>
                      ))
                    ) : (
                      <tr>
                        <td colSpan={5} className="text-fg-muted">
                          No snapshots stored yet.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </section>

            <section className="panel" aria-labelledby="models-heading">
              <div className="panel-header">
                <h2 id="models-heading" className="font-semibold">
                  Models and builds in use
                </h2>
              </div>
              <dl className="grid gap-x-6 gap-y-2 p-4 text-sm sm:grid-cols-[auto_1fr]">
                {status.valuation_models.map((m) => (
                  <div key={m.version} className="contents">
                    <dt className="text-fg-muted">Valuation ({m.variant})</dt>
                    <dd>
                      <code className="font-mono text-xs">{m.version}</code>, trained{" "}
                      {formatDate(m.trained_at)}
                    </dd>
                  </div>
                ))}
                {status.valuation_models.length ? null : (
                  <div className="contents">
                    <dt className="text-fg-muted">Valuation</dt>
                    <dd>No active model.</dd>
                  </div>
                )}
                <dt className="text-fg-muted">Style vectors</dt>
                <dd>
                  {status.style_build ? (
                    <>
                      Build <span className="num">{status.style_build.id}</span>, built{" "}
                      {formatDate(status.style_build.built_at)} from{" "}
                      {status.style_build.window_seasons.join(" and ") || MISSING}
                    </>
                  ) : (
                    "No current build."
                  )}
                </dd>
              </dl>
            </section>

            <section className="panel flex flex-col gap-3 p-4" aria-labelledby="cache-heading">
              <h2 id="cache-heading" className="font-semibold">
                Cached football data
              </h2>
              <p className="text-sm text-fg-muted">
                The web app keeps football data from the API for up to an hour. After an ingest,
                clear it so every page reads the new data.
              </p>
              <form action={refreshFootballCache}>
                <button type="submit" className="btn btn-secondary">
                  Clear cached football data
                </button>
              </form>
            </section>
          </div>
        </div>
      </main>
    </>
  );
}
