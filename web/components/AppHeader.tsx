"use client";

import { Calendar, CircleUser, Ellipsis, House, MapPin } from "lucide-react";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { selectionQuery } from "@/lib/selection";
import { useAccount } from "@/lib/useAccount";

export function AppHeader() {
  // usePathname and useSearchParams suspend while prerendering an unknown dynamic segment such as /clubs/[id].
  return (
    <Suspense fallback={<AppHeaderBar path="" query="" />}>
      <AppHeaderPath />
    </Suspense>
  );
}

function scheduleHref(query: string): string {
  if (!query) return "/?board=schedule";
  return `/${query}&board=schedule`;
}

function standingsHref(query: string, view: string | null): string {
  if (view !== "current" && view !== "projected") return `/standings${query}`;
  if (!query) return `/standings?view=${view}`;
  return `/standings${query}&view=${view}`;
}

function AppHeaderPath() {
  const path = usePathname();
  const params = useSearchParams();
  return <AppHeaderBar path={path} query={selectionQuery(params)} view={params.get("view")} scheduleBoard={params.get("board") === "schedule" || params.has("team")} />;
}

function AppHeaderBar({ path, query, view = null, scheduleBoard = false }: { path: string; query: string; view?: string | null; scheduleBoard?: boolean }) {
  const account = useAccount();
  const accountLabel = account === undefined ? null : account ? account.display_name.trim() || "Account" : "Sign in";
  const home = path === "/" && !scheduleBoard && account != null;
  const schedules = path === "/" && (scheduleBoard || account === null);
  const clubs = path.startsWith("/clubs");
  const standings = path === "/standings" || path.startsWith("/standings/");
  const headToHead = path.startsWith("/head-to-head");
  const locations = path.startsWith("/locations");
  const profile = path.startsWith("/profile");
  const more = clubs || standings || headToHead;

  return (
    <>
    <header className="sticky top-0 z-30 bg-navy text-bone md:border-b md:border-white/10">
      <div className="mx-auto flex max-w-6xl items-center gap-3 px-4 py-3 md:px-6">
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-3">
          <Link href="/" className="shrink-0 whitespace-nowrap text-base font-semibold tracking-tight md:text-sm">
            Premier Gameday HQ
          </Link>
          <nav className="hidden min-w-0 max-w-full flex-wrap items-center gap-1 text-sm md:flex" aria-label="Primary">
            <Link
              href="/"
              aria-current={home ? "page" : undefined}
              className={`rounded-full px-3 py-1.5 ${home ? "bg-gold text-navy" : "text-bone/80 hover:bg-white/10"}`}
            >
              Home
            </Link>
            <Link
              href={scheduleHref(query)}
              aria-current={schedules ? "page" : undefined}
              className={`rounded-full px-3 py-1.5 ${schedules ? "bg-gold text-navy" : "text-bone/80 hover:bg-white/10"}`}
            >
              Schedules
            </Link>
            <Link
              href="/clubs"
              aria-current={clubs ? "page" : undefined}
              className={`rounded-full px-3 py-1.5 ${clubs ? "bg-gold text-navy" : "text-bone/80 hover:bg-white/10"}`}
            >
              Clubs
            </Link>
            <Link
              href={standingsHref(query, view)}
              aria-current={standings ? "page" : undefined}
              className={`rounded-full px-3 py-1.5 ${standings ? "bg-gold text-navy" : "text-bone/80 hover:bg-white/10"}`}
            >
              Standings
            </Link>
            <Link
              href="/head-to-head"
              aria-current={headToHead ? "page" : undefined}
              className={`rounded-full px-3 py-1.5 ${headToHead ? "bg-gold text-navy" : "text-bone/80 hover:bg-white/10"}`}
            >
              Match Up
            </Link>
            <Link
              href="/locations"
              aria-current={locations ? "page" : undefined}
              className={`rounded-full px-3 py-1.5 ${locations ? "bg-gold text-navy" : "text-bone/80 hover:bg-white/10"}`}
            >
              Places
            </Link>
          </nav>
        </div>
        {accountLabel ? (
          <>
            <Link
              href="/profile"
              aria-label={accountLabel}
              aria-current={profile ? "page" : undefined}
              className={`inline-flex size-9 shrink-0 items-center justify-center rounded-full border md:hidden ${profile ? "border-gold text-gold" : "border-gold/80 text-bone"}`}
            >
              <CircleUser className="size-5" aria-hidden="true" />
            </Link>
            <Link
              href="/profile"
              aria-current={profile ? "page" : undefined}
              className={`hidden max-w-40 shrink-0 truncate rounded-full px-3 py-1.5 text-sm md:block ${profile ? "bg-gold text-navy" : "text-bone/80 hover:bg-white/10"}`}
            >
              {accountLabel}
            </Link>
          </>
        ) : (
          <>
            <span className="size-9 shrink-0 md:hidden" aria-hidden="true" />
            <span className="hidden shrink-0 px-3 py-1.5 text-sm md:block" aria-hidden="true">
              &nbsp;
            </span>
          </>
        )}
      </div>
    </header>
    <MobileTabs
      home={home}
      schedules={schedules}
      locations={locations}
      more={more}
      clubs={clubs}
      standings={standings}
      headToHead={headToHead}
      scheduleHref={scheduleHref(query)}
      standingsHref={standingsHref(query, view)}
      here={`${path}|${query}|${view ?? ""}`}
    />
    </>
  );
}

function MobileTabs({
  home,
  schedules,
  locations,
  more,
  clubs,
  standings,
  headToHead,
  scheduleHref: schedulesTo,
  standingsHref: standingsTo,
  here,
}: {
  home: boolean;
  schedules: boolean;
  locations: boolean;
  more: boolean;
  clubs: boolean;
  standings: boolean;
  headToHead: boolean;
  scheduleHref: string;
  standingsHref: string;
  here: string;
}) {
  const [openHere, setOpenHere] = useState<string | null>(null);
  const open = openHere === here;

  useEffect(() => {
    if (!open) return;
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") setOpenHere(null);
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  const tab = "relative flex h-16 flex-col items-center justify-center gap-0.5 text-[11px] font-medium";
  const tone = (active: boolean) => (active ? "text-gold" : "text-stone-400");

  return (
    <>
      {open ? (
        <button type="button" aria-label="Close menu" className="fixed inset-0 z-30 md:hidden" onClick={() => setOpenHere(null)} />
      ) : null}
      <nav className="fixed inset-x-0 bottom-0 z-40 border-t border-stone-200 bg-white pb-[env(safe-area-inset-bottom)] md:hidden" aria-label="Primary">
        {open ? (
          <div id="more-menu" role="menu" aria-label="More" className="absolute right-3 bottom-[calc(100%+0.4rem)] w-44 overflow-hidden rounded-2xl border border-stone-200 bg-bone py-1 shadow-xl">
            <MoreLink href="/clubs" current={clubs} onNavigate={() => setOpenHere(null)}>
              Clubs
            </MoreLink>
            <MoreLink href={standingsTo} current={standings} onNavigate={() => setOpenHere(null)}>
              Standings
            </MoreLink>
            <MoreLink href="/head-to-head" current={headToHead} onNavigate={() => setOpenHere(null)}>
              Match Up
            </MoreLink>
          </div>
        ) : null}
        <ul className="mx-auto grid max-w-lg grid-cols-4">
          <li>
            <Link href="/" aria-current={home ? "page" : undefined} className={`${tab} ${tone(home)}`}>
              {home ? <span className="absolute inset-x-5 top-0 h-0.5 rounded-full bg-gold" /> : null}
              <House className="size-5" aria-hidden="true" fill={home ? "currentColor" : "none"} />
              Home
            </Link>
          </li>
          <li>
            <Link href={schedulesTo} aria-current={schedules ? "page" : undefined} className={`${tab} ${tone(schedules)}`}>
              {schedules ? <span className="absolute inset-x-5 top-0 h-0.5 rounded-full bg-gold" /> : null}
              <Calendar className="size-5" aria-hidden="true" />
              Schedules
            </Link>
          </li>
          <li>
            <Link href="/locations" aria-current={locations ? "page" : undefined} className={`${tab} ${tone(locations)}`}>
              {locations ? <span className="absolute inset-x-5 top-0 h-0.5 rounded-full bg-gold" /> : null}
              <MapPin className="size-5" aria-hidden="true" />
              Places
            </Link>
          </li>
          <li>
            <button
              type="button"
              className={`${tab} w-full ${tone(more || open)}`}
              aria-expanded={open}
              aria-haspopup="menu"
              aria-controls={open ? "more-menu" : undefined}
              onClick={() => setOpenHere(open ? null : here)}
            >
              {more || open ? <span className="absolute inset-x-5 top-0 h-0.5 rounded-full bg-gold" /> : null}
              <Ellipsis className="size-5" aria-hidden="true" />
              More
            </button>
          </li>
        </ul>
      </nav>
    </>
  );
}

function MoreLink({ href, current, onNavigate, children }: { href: string; current: boolean; onNavigate: () => void; children: string }) {
  return (
    <Link
      href={href}
      role="menuitem"
      aria-current={current ? "page" : undefined}
      className={`block px-4 py-2.5 text-sm font-medium ${current ? "bg-white text-gold" : "text-navy"}`}
      onClick={onNavigate}
    >
      {children}
    </Link>
  );
}
