"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { OPERATOR_SECTIONS } from "@/lib/operator-sections";

/**
 * Tabs between the operator console's sections. Display only: it's rendered
 * inside the operator layout, which scouts never see, but every page and
 * server action checks the operator role itself (lib/session.ts).
 */
export function OperatorNav() {
  const pathname = usePathname();
  const current = (href: string) =>
    href === "/operator" ? pathname === href : pathname === href || pathname.startsWith(`${href}/`);
  return (
    <nav aria-label="Operator console" className="border-b border-border">
      <ul className="-mb-px flex flex-wrap gap-1">
        {OPERATOR_SECTIONS.map((s) => (
          <li key={s.key}>
            <Link
              href={s.href}
              className="menu__item rounded-t-md rounded-b-none border-b-2 border-transparent px-3 aria-[current=page]:border-fg"
              aria-current={current(s.href) ? "page" : undefined}
            >
              {s.label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
