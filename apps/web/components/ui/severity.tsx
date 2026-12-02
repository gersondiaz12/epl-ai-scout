import type { Need } from "@/lib/types";

/** A need's severity band. The word is always printed; the dot only repeats it. */
export function Severity({ value }: { value: Need["severity"] }) {
  return (
    <span className="severity" data-severity={value}>
      {value === "none" ? "No need" : value}
    </span>
  );
}
