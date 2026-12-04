import Link from "next/link";
import type { Role } from "@/db/auth-schema";

const LINKS = [
  { section: "account", href: "/account", label: "Account" },
  { section: "shortlists", href: "/shortlists", label: "Shortlists" },
  { section: "reports", href: "/reports", label: "Scouting reports" },
] as const;

export type AccountSection = (typeof LINKS)[number]["section"] | "operator";

/**
 * Navigation for the signed-in area. A row of links on phones and tablets, a
 * sidebar list from 1024px (inside .layout-sidebar). The Operator link shows
 * only for operators; that's display only, the operator page checks the role.
 */
export function AccountNav({ current, role }: { current: AccountSection; role: Role }) {
  const links: { section: AccountSection; href: string; label: string }[] = [...LINKS];
  if (role === "operator") links.push({ section: "operator", href: "/operator", label: "Operator" });

  return (
    <nav aria-label="Your account" className="lg:sticky lg:top-[calc(var(--header-h)+1.5rem)] lg:self-start">
      <ul className="flex flex-wrap gap-1 lg:flex-col">
        {links.map((link) => (
          <li key={link.href}>
            <Link
              href={link.href}
              className="menu__item rounded-md px-3"
              aria-current={link.section === current ? "page" : undefined}
            >
              {link.label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
