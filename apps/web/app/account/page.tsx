import type { Metadata } from "next";
import type { ReactNode } from "react";
import { Suspense } from "react";
import { AccountNav } from "@/components/account-nav";
import { PageLoading } from "@/components/page-loading";
import { SignOutButton } from "@/components/sign-out-button";
import { SiteHeader } from "@/components/site-header";
import type { Role } from "@/db/auth-schema";
import { formatDate } from "@/lib/format";
import { requireAccount } from "@/lib/session";

export const metadata: Metadata = { title: "Your account · EPL AI Scout" };

const ROLE: Record<Role, { label: string; access: string }> = {
  scout: {
    label: "Scout",
    access: "Scouting pages, shortlists and scouting reports.",
  },
  operator: {
    label: "Operator",
    access: "Everything a scout can use, plus data status and operator tools.",
  },
};

export default function AccountPage() {
  return (
    <Suspense fallback={<PageLoading label="Loading your account…" />}>
      <AccountContent />
    </Suspense>
  );
}

function Fact({ label, children, sub }: { label: string; children: ReactNode; sub?: ReactNode }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd className="break-words">{children}</dd>
      {sub ? <dd className="facts__sub">{sub}</dd> : null}
    </div>
  );
}

async function AccountContent() {
  const { user, session } = await requireAccount("/account");
  const role = ROLE[user.role];

  return (
    <>
      <SiteHeader />
      <main className="container-page flex-1 py-6 sm:py-10">
        <div className="layout-sidebar">
          <AccountNav current="account" role={user.role} />

          <div className="stack [--stack-gap:1.5rem]">
            <header className="flex flex-col gap-1">
              <h1 className="text-xl font-semibold sm:text-2xl">Your account</h1>
              <p className="text-fg-muted">Signed in as {user.name}.</p>
            </header>

            <section aria-labelledby="profile-heading" className="flex flex-col gap-3">
              <h2 id="profile-heading" className="eyebrow">
                Profile
              </h2>
              <dl className="facts grid-cols-1 sm:grid-cols-2">
                <Fact label="Name">{user.name}</Fact>
                <Fact label="Email">{user.email}</Fact>
                <Fact label="Role" sub={role.access}>
                  {role.label}
                </Fact>
                <Fact label="Member since">{formatDate(user.createdAt)}</Fact>
              </dl>
              <p className="text-xs text-fg-subtle">
                Your role is set by an operator. New accounts start as scouts.
              </p>
            </section>

            <section aria-labelledby="session-heading" className="flex flex-col gap-3">
              <h2 id="session-heading" className="eyebrow">
                This session
              </h2>
              <dl className="facts grid-cols-1 sm:grid-cols-2">
                <Fact label="Signed in">{formatDate(session.createdAt)}</Fact>
                <Fact
                  label="Stays signed in until"
                  sub="Moves forward each day you use EPL AI Scout."
                >
                  {formatDate(session.expiresAt)}
                </Fact>
              </dl>
              <div className="flex flex-wrap items-center gap-3">
                <SignOutButton className="btn btn-secondary" />
                <p className="text-xs text-fg-subtle">Signs out this browser only.</p>
              </div>
            </section>
          </div>
        </div>
      </main>
    </>
  );
}
