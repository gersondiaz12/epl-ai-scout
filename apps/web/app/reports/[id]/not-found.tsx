import Link from "next/link";
import { SiteHeader } from "@/components/site-header";

/** Same answer for a missing report and someone else's: nothing about it is revealed. */
export default function ReportNotFound() {
  return (
    <>
      <SiteHeader current="reports" />
      <main className="container-page flex-1 py-16">
        <div className="flex max-w-xl flex-col gap-3">
          <p className="eyebrow">Not found</p>
          <h1 className="text-2xl font-semibold">We couldn&apos;t find that report</h1>
          <p className="text-fg-muted">
            It may not exist, or it may belong to another scout. Your own reports are listed on
            your reports page.
          </p>
          <div>
            <Link href="/reports" className="btn btn-primary">
              Your reports
            </Link>
          </div>
        </div>
      </main>
    </>
  );
}
