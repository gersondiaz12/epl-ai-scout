/**
 * The operator console's sections, in nav order. The nav and the guard test
 * (tests/operator-guards.test.ts) both read this, so a section can't be added
 * without a page that checks the operator role.
 */
export const OPERATOR_SECTIONS = [
  { key: "status", href: "/operator", label: "Status" },
  { key: "identity", href: "/operator/identity", label: "Identity" },
  { key: "ingestion", href: "/operator/ingestion", label: "Ingestion" },
  { key: "valuation", href: "/operator/valuation", label: "Valuation" },
  { key: "archetypes", href: "/operator/archetypes", label: "Archetypes" },
  { key: "reports", href: "/operator/reports", label: "Report checks" },
] as const;

export type OperatorSection = (typeof OPERATOR_SECTIONS)[number]["key"];
