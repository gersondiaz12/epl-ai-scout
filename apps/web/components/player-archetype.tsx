import { NotAvailable } from "@/components/ui/not-available";
import { formatNumber } from "@/lib/format";
import type { ArchetypeMissing, PlayerArchetype } from "@/lib/types";

/** Why a player has no archetype, as text. */
export const ARCHETYPE_MISSING: Record<ArchetypeMissing, string> = {
  no_active_fit: "",
  no_style_vector: "None: no style data (goalkeepers and players under the minutes bar)",
  no_archetypes: "None: this position's playing styles didn't split into reliable groups",
};

/**
 * A player's playstyle archetype as text: the name from the API, or why
 * there is none. "Not yet available" when no archetype set is active.
 */
export function ArchetypeValue({
  archetype,
  missing,
}: {
  archetype: PlayerArchetype | null | undefined;
  missing: ArchetypeMissing | null | undefined;
}) {
  if (archetype) return <span className="text-fg">{archetype.name}</span>;
  if (!missing || missing === "no_active_fit") return <NotAvailable />;
  return <span>{ARCHETYPE_MISSING[missing]}</span>;
}

/** Profile line: the archetype, and how many the position has. */
export function ArchetypeLine({
  archetype,
  missing,
  poolName,
}: {
  archetype: PlayerArchetype | null;
  missing: ArchetypeMissing | null;
  poolName: string;
}) {
  return (
    <p className="text-sm text-fg-muted">
      <span className="font-medium text-fg">Archetype: </span>
      <ArchetypeValue archetype={archetype} missing={missing} />
      {archetype ? (
        <>
          {" "}
          (one of <span className="num">{formatNumber(archetype.of)}</span> {poolName} archetypes)
        </>
      ) : null}
    </p>
  );
}
