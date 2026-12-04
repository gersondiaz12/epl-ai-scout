"use server";

import { updateTag } from "next/cache";
import { requireOperator } from "@/lib/session";

/**
 * Operators only: drop the web app's cached football data (the "football"
 * cache tag in lib/api.ts), so pages read fresh from FastAPI after an ingest.
 * The role is checked here, not just on the page: anyone can post to a
 * server action.
 */
export async function refreshFootballCache(): Promise<void> {
  await requireOperator("/operator");
  updateTag("football");
}
