import { NextResponse, type NextRequest } from "next/server";
import { ApiAuthError, lookupReport } from "@/lib/api-auth";
import type { ReportProgress } from "@/lib/report-status";
import { getCurrentUser } from "@/lib/session";
import { SLOTS } from "@/lib/types";

/**
 * The stored state of one player's report for one need, for the report page
 * to poll while a report is being written. Signed-in users only. Returns the
 * state and nothing else: no draft, no figures (the page reloads for those).
 * A route handler, not a server action, so it can run while the "Write report"
 * action is still pending (server actions from one client run one at a time).
 */
export async function GET(request: NextRequest) {
  if (!(await getCurrentUser())) {
    return NextResponse.json({ error: "Not signed in." }, { status: 401 });
  }
  const q = request.nextUrl.searchParams;
  const playerId = Number(q.get("player"));
  const clubSlug = q.get("club") ?? "";
  const slot = q.get("slot") ?? "";
  if (
    !Number.isSafeInteger(playerId) ||
    playerId <= 0 ||
    !/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(clubSlug) ||
    !(SLOTS as readonly string[]).includes(slot)
  ) {
    return NextResponse.json({ error: "Unknown player or need." }, { status: 400 });
  }
  try {
    const r = await lookupReport({ playerId, clubSlug, slot });
    const body: ReportProgress = {
      status: r.status,
      reason: r.reason,
      attempt_number: r.attempt_number,
      attempted_at: r.attempted_at,
    };
    return NextResponse.json(body, { headers: { "cache-control": "no-store" } });
  } catch (e) {
    const status = e instanceof ApiAuthError && [401, 404, 422].includes(e.status) ? e.status : 502;
    return NextResponse.json({ error: "No status available." }, { status });
  }
}
