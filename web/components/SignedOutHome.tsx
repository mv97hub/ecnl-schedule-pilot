import Link from "next/link";

import { ProviderSignIn } from "@/components/ProviderSignIn";

const BROWSE = [
  { href: "/?board=schedule", label: "Schedules" },
  { href: "/clubs", label: "Clubs" },
  { href: "/standings", label: "Standings" },
  { href: "/head-to-head", label: "Match Up" },
  { href: "/locations", label: "Places" },
] as const;

function StepNumber({ children }: { children: string }) {
  return (
    <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-gold text-sm font-semibold text-navy">
      {children}
    </span>
  );
}

function PublicField() {
  return (
    <aside className="hidden w-60 shrink-0 lg:block">
      <div className="rounded-2xl bg-navy px-4 pb-3 pt-4">
        <svg viewBox="0 0 240 112" className="h-auto w-full text-gold" aria-hidden="true">
          <rect x="6" y="6" width="228" height="100" rx="6" fill="none" stroke="currentColor" strokeWidth="2" />
          <line x1="120" y1="6" x2="120" y2="106" stroke="currentColor" strokeWidth="2" />
          <circle cx="120" cy="56" r="16" fill="none" stroke="currentColor" strokeWidth="2" />
          <circle cx="120" cy="56" r="1.5" fill="currentColor" />
          <rect x="6" y="30" width="32" height="52" fill="none" stroke="currentColor" strokeWidth="2" />
          <rect x="202" y="30" width="32" height="52" fill="none" stroke="currentColor" strokeWidth="2" />
          <path d="M6 42 H16 V70 H6" fill="none" stroke="currentColor" strokeWidth="2" />
          <path d="M234 42 H224 V70 H234" fill="none" stroke="currentColor" strokeWidth="2" />
        </svg>
        <p className="mt-2 text-center text-xs font-medium text-gold">Games and fields stay public</p>
      </div>
    </aside>
  );
}

export function SignedOutHome() {
  return (
    <div className="min-h-full bg-bone">
      <main className="mx-auto max-w-6xl px-4 py-6 sm:px-6 sm:py-8 lg:py-10">
        <div className="flex items-start justify-between gap-8">
          <div className="max-w-xl">
            <h1 className="text-3xl font-semibold tracking-tight text-navy sm:text-4xl">Three steps to your gameday</h1>
            <p className="mt-2 text-sm leading-6 text-stone-500 sm:text-base">
              Upcoming games and fields, once we know your teams. Favorites come first. Your home address comes next.
            </p>
          </div>
          <PublicField />
        </div>

        <div className="mt-6 grid grid-cols-1 gap-3 lg:mt-8 lg:grid-cols-3 lg:items-stretch lg:gap-4">
          <article className="rounded-3xl border border-stone-200 bg-white p-4 shadow-sm lg:p-5" aria-labelledby="step-sign-in">
            <div className="flex items-center gap-3 lg:block">
              <StepNumber>1</StepNumber>
              <h2 id="step-sign-in" className="text-lg font-semibold text-navy lg:mt-4">
                Sign in
              </h2>
            </div>
            <p className="mt-2 text-sm text-stone-500">Google or Apple. Those are the only ways in.</p>
            <div className="mt-4">
              <ProviderSignIn nextQuery="?next=/" />
            </div>
            <p className="mt-3 hidden text-xs text-stone-500 lg:block">No email on this page. Favorites come next.</p>
          </article>

          <article className="rounded-3xl border border-stone-200 bg-white p-4 shadow-sm lg:p-5" aria-labelledby="step-favorites">
            <div className="flex items-center gap-3 lg:block">
              <StepNumber>2</StepNumber>
              <h2 id="step-favorites" className="text-lg font-semibold text-navy lg:mt-4">
                Pick favorite teams
              </h2>
            </div>
            <p className="mt-2 text-sm text-stone-500 lg:hidden">First after sign-in. Choose the squads you follow.</p>
            <p className="mt-3 hidden text-sm text-stone-500 lg:block">
              This is first after sign-in. Choose the squads you follow. Nothing is selected yet.
            </p>
            <div className="mt-4 hidden rounded-2xl bg-gold-soft px-4 py-3 lg:block">
              <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-[#8c6d12]">Order after sign-in</p>
              <ol className="mt-2 space-y-2 text-sm font-medium text-navy">
                <li className="flex items-center gap-2">
                  <span className="flex size-5 items-center justify-center rounded-full bg-gold text-[11px] font-semibold text-navy">1</span>
                  Favorite teams
                </li>
                <li className="flex items-center gap-2">
                  <span className="flex size-5 items-center justify-center rounded-full bg-gold text-[11px] font-semibold text-navy">2</span>
                  Home address
                </li>
              </ol>
            </div>
          </article>

          <p className="flex justify-center lg:hidden" aria-hidden="true">
            <span className="rounded-full bg-gold px-3 py-1 text-xs font-semibold text-navy">then</span>
          </p>

          <article className="rounded-3xl border border-stone-200 bg-white p-4 shadow-sm lg:p-5" aria-labelledby="step-address">
            <div className="flex items-center gap-3 lg:block">
              <div className="flex items-center gap-2">
                <span className="hidden rounded-full bg-gold px-2.5 py-1 text-[11px] font-semibold text-navy lg:inline-flex">then</span>
                <StepNumber>3</StepNumber>
              </div>
              <h2 id="step-address" className="text-lg font-semibold text-navy lg:mt-4">
                Set your home address
              </h2>
            </div>
            <p className="mt-2 text-sm text-stone-500 lg:hidden">Then add home, so games can follow the fields you use.</p>
            <p className="mt-3 hidden text-sm text-stone-500 lg:block">
              Then add home, so upcoming games can be lined up by the fields you use.
            </p>
            <div className="mt-4 hidden rounded-2xl bg-gold-soft px-4 py-3 lg:block">
              <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-[#8c6d12]">Why it comes second</p>
              <p className="mt-2 text-sm leading-5 text-navy">
                Favorites decide which games. Home decides which fields are closest. Not collected on this screen.
              </p>
            </div>
          </article>
        </div>

        <section className="mt-3 flex flex-col gap-4 rounded-3xl border border-stone-200 bg-white px-4 py-4 shadow-sm lg:mt-4 lg:flex-row lg:items-center lg:justify-between lg:px-5" aria-label="Keep browsing">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-gold">Keep browsing</p>
            <h2 className="mt-1 text-base font-semibold text-navy">No account needed</h2>
            <p className="mt-1 text-sm text-stone-500">Schedules, clubs, standings, matchups, and field notes stay open.</p>
          </div>
          <nav aria-label="Browse without an account" className="flex flex-wrap gap-2">
            {BROWSE.map((item) => (
              <Link
                key={item.href}
                href={item.href}
                className="rounded-full border border-stone-300 bg-white px-3 py-1.5 text-sm font-medium text-navy hover:bg-bone"
              >
                {item.label}
              </Link>
            ))}
          </nav>
        </section>
      </main>
    </div>
  );
}
