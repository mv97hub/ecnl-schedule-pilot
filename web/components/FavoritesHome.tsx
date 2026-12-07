"use client";

import { ArrowLeftRight, Building2, ChevronRight, MapPin } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import { ClubMark } from "@/components/ClubMark";
import { KindBadge, eventKind } from "@/components/KindBadge";
import { HomeFieldMap, type HomePin } from "@/components/HomeFieldMap";
import { RatingLine, TipCounts } from "@/components/TipMarks";
import { fetchWeekendMap } from "@/lib/api";
import { formatKickoff } from "@/lib/format";
import { homeChipLabel, homeFilterTeams, homeMatchupHref, type HomeSquad } from "@/lib/homeTeams";
import type { WeekendGame, WeekendMap, WeekendNote, WeekendRecent, WeekendTipCounts } from "@/lib/types";
import { venueGuideHref } from "@/lib/venueKey";

function parseDay(value: string): Date {
  const [year, month, day] = value.split("-").map(Number);
  return new Date(Date.UTC(year, (month || 1) - 1, day || 1));
}

function formatDay(date: Date): string {
  return date.toISOString().slice(0, 10);
}

function addDays(value: string, count: number): string {
  const date = parseDay(value);
  date.setUTCDate(date.getUTCDate() + count);
  return formatDay(date);
}

function eachDay(start: string, end: string): string[] {
  if (!start || !end || start > end) return [];
  const days: string[] = [];
  let cursor = start;
  while (cursor <= end) {
    days.push(cursor);
    cursor = addDays(cursor, 1);
  }
  return days;
}

function dayLabel(day: string): string {
  return new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York",
    weekday: "short",
    month: "short",
    day: "numeric",
  }).format(new Date(`${day}T16:00:00Z`));
}

function squadLabel(game: { squad: HomeSquad }): string {
  return homeChipLabel(game.squad);
}

function inWindow(day: string, start: string, end: string): boolean {
  return day >= start && day <= end;
}

function tipTotal(tips: WeekendTipCounts | undefined): number {
  if (!tips) return 0;
  return tips.hotels + tips.restaurants + tips.hangouts + tips.activities + tips.parking;
}

function noteHasFamilyInfo(note: WeekendNote): boolean {
  return (note.scores?.ratings_count ?? 0) > 0 || tipTotal(note.tips) > 0;
}

type Kickoff = {
  gameId: number;
  clock: string;
  field: string | null;
  squad: string;
  side: "home" | "away";
  opponent: string;
  logo: string | null;
  status: WeekendGame["status"];
  teamId: number;
  opponentId: number;
  clubKey: string | null;
  kind: string | null;
  tier: string;
};

type Stop = {
  id: string;
  day: string;
  complex: string;
  city: string;
  state: string;
  venueKey: string;
  pin: { latitude: number; longitude: number } | null;
  note: WeekendNote;
  kickoffs: Kickoff[];
  eventLabel: string | null;
  events: string[];
};

function stopDomId(day: string, venueKey: string): string {
  return `${day}-${venueKey}`.replace(/[^a-zA-Z0-9_-]+/g, "-");
}

function tripLabels(games: WeekendGame[]): Map<number, string> {
  const groups = new Map<string, WeekendGame[]>();
  for (const game of games) {
    const kind = (game.competition_kind || "").toLowerCase();
    if (kind !== "showcase" && kind !== "tournament" && kind !== "playoff") continue;
    const label = (game.event || "").trim();
    if (!label) continue;
    const key = `${kind}|${label.toLowerCase()}|${game.venue_key}`;
    const list = groups.get(key) ?? [];
    list.push(game);
    groups.set(key, list);
  }
  const labels = new Map<number, string>();
  for (const list of groups.values()) {
    if (list.length < 2) continue;
    const earliest = [...list].sort((a, b) => a.day.localeCompare(b.day) || a.starts_at.localeCompare(b.starts_at))[0];
    labels.set(earliest.id, (earliest.event || "").trim());
  }
  return labels;
}

function showcaseEventKey(game: WeekendGame): string | null {
  const kind = (game.competition_kind || "").toLowerCase();
  if (kind !== "showcase" && kind !== "tournament" && kind !== "playoff") return null;
  const label = (game.event || "").trim();
  if (!label) return null;
  return `${kind}|${label.toLowerCase()}`;
}

function buildStops(games: WeekendGame[]): Stop[] {
  const labels = tripLabels(games);
  const groups = new Map<string, Stop>();
  for (const game of games) {
    const key = stopDomId(game.day, game.venue_key);
    const when = formatKickoff(game.starts_at, game.timezone);
    const kickoff: Kickoff = {
      gameId: game.id,
      clock: when.clock,
      field: game.field_name,
      squad: squadLabel(game),
      side: game.side,
      opponent: game.opponent_club_name || game.opponent_name,
      logo: game.opponent_logo_url,
      status: game.status,
      teamId: game.squad.id,
      opponentId: game.opponent_id,
      clubKey: game.opponent_club_key,
      kind: eventKind(game),
      tier: game.squad.tier,
    };
    const eventKey = showcaseEventKey(game);
    const current = groups.get(key);
    if (current) {
      current.kickoffs.push(kickoff);
      if (!current.pin && game.pin) current.pin = game.pin;
      if (!noteHasFamilyInfo(current.note)) current.note = game.note;
      if (labels.has(game.id)) current.eventLabel = labels.get(game.id) ?? current.eventLabel;
      if (eventKey && !current.events.includes(eventKey)) current.events.push(eventKey);
      continue;
    }
    groups.set(key, {
      id: key,
      day: game.day,
      complex: game.complex_name,
      city: game.city,
      state: game.state,
      venueKey: game.venue_key,
      pin: game.pin,
      note: game.note,
      kickoffs: [kickoff],
      eventLabel: labels.get(game.id) ?? null,
      events: eventKey ? [eventKey] : [],
    });
  }
  return [...groups.values()];
}

function sharedShowcaseNumbers(stops: Stop[], numbered: Map<string, number>): Map<string, number> {
  const byEvent = new Map<string, string[]>();
  for (const stop of stops) {
    for (const key of stop.events) {
      const list = byEvent.get(key) ?? [];
      list.push(stop.id);
      byEvent.set(key, list);
    }
  }
  const shared = new Map(numbered);
  for (const stop of stops) {
    if (numbered.has(stop.id) || stop.events.length === 0) continue;
    const choices = new Set<number>();
    let agreed = true;
    for (const key of stop.events) {
      const found = new Set<number>();
      for (const id of byEvent.get(key) ?? []) {
        const number = numbered.get(id);
        if (number != null) found.add(number);
      }
      if (found.size !== 1) {
        agreed = false;
        break;
      }
      choices.add([...found][0]);
    }
    if (agreed && choices.size === 1) shared.set(stop.id, [...choices][0]);
  }
  return shared;
}

type OpponentSquad = { label: string; side: "home" | "away"; teamId: number; opponentId: number; tier: string };

type OpponentRow = {
  key: string;
  name: string;
  logo: string | null;
  day: string;
  clubKey: string | null;
  squads: OpponentSquad[];
};

function matchupHref(squad: OpponentSquad): string {
  return homeMatchupHref(squad.teamId, squad.opponentId, squad.tier);
}

function opponentHref(opponent: OpponentRow): string | null {
  if (opponent.clubKey) return `/clubs/${encodeURIComponent(opponent.clubKey)}`;
  const squad = opponent.squads[0];
  return squad ? matchupHref(squad) : null;
}

function buildOpponents(games: WeekendGame[]): OpponentRow[] {
  const groups = new Map<string, OpponentRow>();
  for (const game of games) {
    const name = game.opponent_club_name || game.opponent_name;
    const key = `${game.day}|${name}`;
    const squad = { label: squadLabel(game), side: game.side, teamId: game.squad.id, opponentId: game.opponent_id, tier: game.squad.tier };
    const clubKey = (game.opponent_club_key || "").trim() || null;
    const current = groups.get(key);
    if (current) {
      if (!current.clubKey && clubKey) current.clubKey = clubKey;
      if (!current.squads.some((item) => item.teamId === squad.teamId && item.opponentId === squad.opponentId)) {
        current.squads.push(squad);
      }
      continue;
    }
    groups.set(key, { key, name, logo: game.opponent_logo_url, day: game.day, clubKey, squads: [squad] });
  }
  return [...groups.values()];
}

const RESULT_STYLE = {
  W: "bg-win text-white",
  D: "bg-stone-400 text-white",
  L: "bg-red-600 text-white",
} as const;

const RESULT_WORD = {
  W: "Win",
  D: "Draw",
  L: "Loss",
} as const;

function scoreLine(game: WeekendRecent): string {
  return `${game.goals_for}\u2013${game.goals_against}`;
}

function matchupLine(game: WeekendRecent): string {
  const opponent = game.opponent_club_name || game.opponent_name;
  return `${squadLabel(game)} ${game.side === "home" ? "vs" : "at"} ${opponent}`;
}

function venueLine(game: WeekendRecent): string {
  return game.field_name ? `${game.complex_name} · ${game.field_name}` : game.complex_name;
}

function leagueName(game: WeekendRecent): string | null {
  const tier = game.squad.tier?.trim() ?? "";
  return tier.length > 0 ? tier : null;
}

function tipHref(venueKey: string): string {
  return `/locations/${encodeURIComponent(venueKey)}/tip`;
}

function RecentGames({ games }: { games: WeekendRecent[] }) {
  return (
    <section className="mt-3" aria-label="Last 3 games" data-recent-count={games.length}>
      <p className="text-[11px] font-semibold uppercase tracking-wide text-gold">Last 3 games</p>
      {games.length === 0 ? <p className="mt-2 text-sm text-bone/70" data-recent-empty>No played games yet.</p> : null}
      {games.length > 0 ? (
        <ul className="mt-2 grid gap-2 lg:grid-cols-3">
          {games.map((game) => {
            const score = scoreLine(game);
            const matchup = matchupLine(game);
            const venue = venueLine(game);
            const league = leagueName(game);
            return (
              <li key={game.id}>
                <Link
                  href={tipHref(game.venue_key)}
                  className="flex items-center gap-3 rounded-2xl border border-gold/80 bg-white/[0.06] px-3 py-2.5 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-gold"
                  data-recent-game={game.id}
                  data-result={game.result}
                  data-league={league ?? ""}
                  aria-label={`${RESULT_WORD[game.result]}, ${score}, ${matchup}. Add a family tip for ${venue}`}
                >
                  <div className="flex w-14 shrink-0 flex-col items-center gap-1">
                    <p className="text-xl font-bold leading-none tabular-nums text-white">{score}</p>
                    <span
                      className={`inline-flex size-5 items-center justify-center rounded-full text-[11px] font-semibold ${RESULT_STYLE[game.result]}`}
                      aria-label={RESULT_WORD[game.result]}
                    >
                      {game.result}
                    </span>
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="text-xs text-bone/70">{dayLabel(game.day)}</p>
                    <p className="text-sm font-semibold leading-snug text-white">{matchup}</p>
                    <KindBadge kind={eventKind(game)} />
                    <p className={`text-xs leading-snug ${league ? "text-gold/90" : "text-bone/70"}`}>
                      {league ? (
                        <>
                          <span className="font-semibold text-gold">{league}</span>
                          <span aria-hidden="true"> · </span>
                        </>
                      ) : null}
                      {venue}
                    </p>
                  </div>
                  <ChevronRight className="size-5 shrink-0 text-gold" aria-hidden="true" />
                </Link>
              </li>
            );
          })}
        </ul>
      ) : null}
    </section>
  );
}

function statusLabel(status: WeekendGame["status"]): string | null {
  if (status === "POSTPONED") return "Postponed";
  if (status === "CANCELLED") return "Cancelled";
  return null;
}

export function FavoritesHome() {
  const [payload, setPayload] = useState<WeekendMap | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [enabledTeams, setEnabledTeams] = useState<number[]>([]);
  const [selected, setSelected] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    fetchWeekendMap()
      .then((next) => {
        if (!active) return;
        setPayload(next);
        setStart(next.window_start);
        setEnd(next.window_end);
        setEnabledTeams(homeFilterTeams(next.teams, next.games).map((team) => team.id));
        setError(null);
      })
      .catch((err: unknown) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Schedule unavailable");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const rangeDays = useMemo(
    () => (payload ? eachDay(payload.range_start, payload.range_end) : []),
    [payload],
  );
  const filterTeams = useMemo(() => (payload ? homeFilterTeams(payload.teams, payload.games) : []), [payload]);
  const windowStart = start || payload?.window_start || "";
  const windowEnd = end || payload?.window_end || "";
  const visibleGames = useMemo(
    () =>
      payload
        ? payload.games.filter((game) => inWindow(game.day, windowStart, windowEnd) && enabledTeams.includes(game.squad.id))
        : [],
    [payload, windowStart, windowEnd, enabledTeams],
  );
  const stops = useMemo(() => buildStops(visibleGames), [visibleGames]);
  const opponents = useMemo(() => buildOpponents(visibleGames), [visibleGames]);
  const pins = useMemo(() => {
    const marked: HomePin[] = [];
    const byPoint = new Map<string, HomePin>();
    for (const stop of stops) {
      if (!stop.pin) continue;
      const point = `${stop.pin.latitude.toFixed(5)},${stop.pin.longitude.toFixed(5)}`;
      const existing = byPoint.get(point);
      if (existing) {
        existing.label = `${existing.label}; ${dayLabel(stop.day)}`;
        continue;
      }
      const pin: HomePin = {
        id: stop.id,
        latitude: stop.pin.latitude,
        longitude: stop.pin.longitude,
        label: `${dayLabel(stop.day)} · ${stop.complex}, ${stop.city}`,
        number: marked.length + 1,
      };
      marked.push(pin);
      byPoint.set(point, pin);
    }
    return marked;
  }, [stops]);
  const pinNumber = useMemo(() => {
    const numbers = new Map<string, number>();
    for (const stop of stops) {
      if (!stop.pin) continue;
      const match = pins.find(
        (pin) => pin.latitude.toFixed(5) === stop.pin?.latitude.toFixed(5) && pin.longitude.toFixed(5) === stop.pin.longitude.toFixed(5),
      );
      if (match) numbers.set(stop.id, match.number);
    }
    return sharedShowcaseNumbers(stops, numbers);
  }, [pins, stops]);
  const pinFocus = selected ? (pins.find((pin) => pin.id === selected)?.id ?? pins.find((pin) => pinNumber.get(selected) === pin.number)?.id ?? null) : null;

  function chooseStart(value: string) {
    if (!payload || !value || value < payload.range_start || value > payload.range_end) return;
    const next = value > windowEnd ? windowEnd : value;
    setStart(next);
    setSelected(null);
  }

  function chooseEnd(value: string) {
    if (!payload || !value || value < payload.range_start || value > payload.range_end) return;
    const next = value < windowStart ? windowStart : value;
    setEnd(next);
    setSelected(null);
  }

  function toggleTeam(id: number) {
    setEnabledTeams((current) => (current.includes(id) ? current.filter((teamId) => teamId !== id) : [...current, id]));
    setSelected(null);
  }

  function showStop(id: string) {
    setSelected(id);
    document.getElementById(`stop-${id}`)?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  return (
    <div className="min-h-full bg-bone">
      <section className="bg-navy text-bone">
        <div className="mx-auto max-w-6xl px-4 py-3 sm:px-6">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            {payload?.club_name ? <ClubMark name={payload.club_name} src={payload.club_logo_url} size="sm" /> : null}
            <h1 className="min-w-0 truncate text-xl font-semibold tracking-tight text-white">
              {payload?.club_name ?? (loading ? "Loading" : "Choose a club or a team")}
            </h1>
            {payload?.club_games ? <p className="text-sm font-semibold text-gold">Club games</p> : null}
            <div className="ml-auto flex flex-wrap gap-x-4 gap-y-1 text-sm font-medium">
              <Link href="/profile/favorites" className="text-white/60 no-underline md:text-white md:underline md:underline-offset-4">
                Edit club and teams
              </Link>
            </div>
          </div>
          {payload?.has_favorites ? <RecentGames games={payload.recent ?? []} /> : null}
        </div>
      </section>

      <main className="mx-auto max-w-6xl px-4 py-6 sm:px-6">
        {loading ? <p className="text-sm text-stone-500">Loading your next three months.</p> : null}
        {error ? <p className="text-sm text-ink">{error}</p> : null}
        {payload && !payload.has_favorites ? (
          <section className="rounded-2xl border border-stone-200 bg-white px-4 py-4 shadow-sm">
            <h2 className="text-lg font-semibold text-navy">
              <Link href="/profile/favorites" className="underline underline-offset-4">
                Pick your club and teams
              </Link>
            </h2>
            <p className="mt-1 text-sm text-stone-500">Add one club and up to four teams under Favorites.</p>
          </section>
        ) : null}

        {payload?.has_favorites ? (
          <>
            {filterTeams.length > 0 ? (
              <section className="mb-6" aria-label="Teams" data-team-count={filterTeams.length} data-enabled-count={enabledTeams.length}>
                <h2 className="text-xl font-semibold text-navy">Teams</h2>
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  {filterTeams.map((team) => {
                    const on = enabledTeams.includes(team.id);
                    const compact = homeChipLabel(team);
                    return (
                      <button
                        key={team.id}
                        type="button"
                        aria-pressed={on}
                        data-team-id={team.id}
                        data-team-tier={team.tier ?? ""}
                        data-chip={compact}
                        onClick={() => toggleTeam(team.id)}
                        className={`inline-flex w-fit max-w-full shrink-0 rounded-full px-4 py-2 text-sm font-semibold md:px-3 md:py-1.5 md:font-medium ${on ? "bg-navy text-white" : "border border-stone-300 bg-white text-stone-500"}`}
                      >
                        <span className="md:hidden">{compact}</span>
                        <span className="hidden md:inline">{homeChipLabel(team, { name: true })}</span>
                      </button>
                    );
                  })}
                </div>
              </section>
            ) : null}
            <section className="min-w-0" aria-label="Upcoming opponents" data-opponent-count={opponents.length}>
              <h2 className="text-xl font-semibold text-navy">Upcoming opponents</h2>
              {opponents.length === 0 ? <p className="mt-3 text-sm text-stone-500">No opponents in this window.</p> : null}
              <ul data-opponent-row className="opponent-scroll mt-3 flex w-full min-w-0 flex-nowrap items-start gap-4 overflow-x-auto pb-3 snap-x snap-mandatory">
                {opponents.map((opponent) => {
                  const href = opponentHref(opponent);
                  const crest = (
                    <>
                      <ClubMark name={opponent.name} src={opponent.logo} />
                      <span className="max-w-full text-sm font-semibold leading-snug text-navy">{opponent.name}</span>
                    </>
                  );
                  return (
                    <li key={opponent.key} data-opponent-card className="flex w-40 shrink-0 snap-start flex-col items-center gap-1.5 px-1 text-center">
                      {href ? (
                        <Link href={href} className="flex w-full flex-col items-center gap-2 text-navy no-underline">
                          {crest}
                        </Link>
                      ) : (
                        <div className="flex w-full flex-col items-center gap-2">{crest}</div>
                      )}
                      <span className="text-xs text-stone-500">{dayLabel(opponent.day)}</span>
                      {opponent.squads.map((squad) => (
                        <Link
                          key={`${squad.teamId}-${squad.opponentId}`}
                          href={matchupHref(squad)}
                          className="text-xs font-medium leading-snug text-navy underline underline-offset-4"
                        >
                          {squad.label} · {squad.side === "home" ? "vs" : "at"} · Match Up
                        </Link>
                      ))}
                    </li>
                  );
                })}
              </ul>
            </section>

            <section className="mt-6 grid items-start gap-6 lg:grid-cols-2">
            <section className="order-2 lg:order-1" aria-label="Upcoming locations">
              <h2 className="text-xl font-semibold text-navy">Upcoming locations</h2>
              {stops.length === 0 ? <p className="mt-3 text-sm text-stone-500">No games in this window.</p> : null}
              <ol className="mt-3 space-y-3" data-location-count={stops.length} data-pin-count={pins.length}>
                {stops.map((stop) => {
                  const number = pinNumber.get(stop.id);
                  const place = venueGuideHref(stop.complex, stop.city, stop.state);
                  return (
                    <li key={stop.id} id={`stop-${stop.id}`}>
                      <article
                        className={`rounded-2xl border bg-white p-4 shadow-sm ${selected === stop.id ? "border-gold" : "border-stone-200"}`}
                        data-location-row={stop.day}
                      >
                        <button type="button" className="w-full text-left" onClick={() => setSelected(stop.id)}>
                          <div className="flex items-baseline justify-between gap-3">
                            <h3 className="text-lg font-semibold text-navy">
                              {number ? <span className="mr-2 inline-flex size-6 items-center justify-center rounded-full bg-navy text-xs text-white">{number}</span> : null}
                              {dayLabel(stop.day)}
                            </h3>
                            <p className="text-sm text-stone-500">{stop.city}, {stop.state}</p>
                          </div>
                          <p className="mt-1 font-semibold text-ink">{stop.complex}</p>
                          {stop.eventLabel ? <p className="mt-1 text-xs font-semibold uppercase tracking-wide text-navy" data-event-label>{stop.eventLabel}</p> : null}
                        </button>
                        <ul className="mt-2 space-y-2">
                          {stop.kickoffs.map((kick) => {
                            const label = statusLabel(kick.status);
                            return (
                              <li key={`${kick.gameId}-${kick.teamId}`} className="text-sm text-ink">
                                <button type="button" className="flex w-full items-center gap-2 text-left" onClick={() => setSelected(stop.id)}>
                                  <ClubMark name={kick.opponent} src={kick.logo} size="sm" />
                                  <span>
                                    <span className="font-semibold text-navy">{kick.clock}</span>
                                    {kick.field ? ` · ${kick.field}` : ""} · {kick.squad} · {kick.side === "home" ? "vs" : "at"} {kick.opponent}
                                    {label ? <span className="ml-2 font-semibold text-stone-500">{label}</span> : null}
                                    {kick.kind && kick.kind !== "conference" ? <span className="ml-2"><KindBadge kind={kick.kind} /></span> : null}
                                  </span>
                                </button>
                              </li>
                            );
                          })}
                        </ul>
                        <div className="mt-3 flex flex-col gap-2">
                          {stop.kickoffs.map((kick) => {
                            const matchup = homeMatchupHref(kick.teamId, kick.opponentId, kick.tier);
                            return (
                              <div key={`${kick.gameId}-${kick.teamId}`} className="flex flex-wrap gap-2 text-sm font-medium">
                                <Link
                                  href={place}
                                  aria-label={`Places, ${stop.complex}`}
                                  data-game-link="places"
                                  className="inline-flex items-center gap-1 rounded-full border border-stone-300 bg-white px-3 py-1.5 text-navy hover:border-gold"
                                >
                                  <MapPin className="size-3.5" aria-hidden="true" />
                                  Places
                                </Link>
                                <Link
                                  href={matchup}
                                  aria-label={`Match-up, ${kick.squad} versus ${kick.opponent}`}
                                  data-game-link="matchup"
                                  className="inline-flex items-center gap-1 rounded-full border border-stone-300 bg-white px-3 py-1.5 text-navy hover:border-gold"
                                >
                                  <ArrowLeftRight className="size-3.5" aria-hidden="true" />
                                  Match-up
                                </Link>
                                {kick.clubKey ? (
                                  <Link
                                    href={`/clubs/${encodeURIComponent(kick.clubKey)}`}
                                    aria-label={`Club, ${kick.opponent}`}
                                    data-game-link="club"
                                    className="inline-flex items-center gap-1 rounded-full border border-stone-300 bg-white px-3 py-1.5 text-navy hover:border-gold"
                                  >
                                    <Building2 className="size-3.5" aria-hidden="true" />
                                    Club
                                  </Link>
                                ) : null}
                              </div>
                            );
                          })}
                        </div>
                        <FamilyFacts note={stop.note} />
                      </article>
                    </li>
                  );
                })}
              </ol>
            </section>
            <div className="order-1 lg:order-2">
              <WindowSlider
                days={rangeDays}
                start={windowStart}
                end={windowEnd}
                onStart={chooseStart}
                onEnd={chooseEnd}
              />
              <HomeFieldMap
                pins={pins}
                star={payload.home}
                focusId={pinFocus}
                onSelect={showStop}
                className="mt-3 h-80 lg:h-[28rem]"
              />
              <p className="mt-2 text-sm text-stone-500" data-pin-note>
                Pins are stored field locations. They are not confirmed on the ground.
              </p>
            </div>
            </section>
          </>
        ) : null}
      </main>
    </div>
  );
}

function FamilyFacts({ note }: { note: WeekendNote }) {
  const scores = note.scores;
  const tips = note.tips;
  return (
    <div className="mt-3" data-family-facts>
      <RatingLine
        scores={{
          field_quality: scores?.field_quality ?? null,
          referees: scores?.referees ?? null,
          parent_vibe: scores?.parent_vibe ?? null,
          parking_access: scores?.parking_access ?? null,
          amenities: scores?.amenities ?? null,
        }}
      />
      <TipCounts
        className="mt-2"
        spread
        counts={{
          HOTEL: tips?.hotels ?? 0,
          RESTAURANT: tips?.restaurants ?? 0,
          SIDELINE_TIP: tips?.parking ?? 0,
          COFFEE_GAP: tips?.hangouts ?? 0,
          ACTIVITY: tips?.activities ?? 0,
        }}
      />
    </div>
  );
}

function WindowSlider({
  days,
  start,
  end,
  onStart,
  onEnd,
}: {
  days: string[];
  start: string;
  end: string;
  onStart: (day: string) => void;
  onEnd: (day: string) => void;
}) {
  const max = Math.max(days.length - 1, 0);
  const startIndex = Math.max(0, days.indexOf(start));
  const endIndex = Math.max(startIndex, days.indexOf(end));
  const left = max === 0 ? 0 : (startIndex / max) * 100;
  const right = max === 0 ? 0 : 100 - (endIndex / max) * 100;

  return (
    <div data-window-start={start} data-window-end={end} data-range-end={days[max] ?? ""}>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <label className="text-sm font-medium text-navy">
          Start
          <input
            type="date"
            value={start}
            min={days[0]}
            max={end || days[max]}
            onChange={(event) => onStart(event.target.value)}
            className="mt-1 block h-10 rounded-xl border border-stone-200 bg-white px-3 text-sm text-navy"
          />
        </label>
        <label className="text-sm font-medium text-navy">
          Finish
          <input
            type="date"
            value={end}
            min={start || days[0]}
            max={days[max]}
            onChange={(event) => onEnd(event.target.value)}
            className="mt-1 block h-10 rounded-xl border border-stone-200 bg-white px-3 text-sm text-navy"
          />
        </label>
      </div>
      <div className="relative mt-4 h-8">
        <div className="absolute top-3 right-3 left-3 h-1 rounded-full bg-stone-200" />
        <div className="absolute top-3 h-1 rounded-full bg-navy" style={{ left: `calc(${left}% + 0.25rem)`, right: `calc(${right}% + 0.25rem)` }} />
        <input
          type="range"
          className="window-range"
          aria-label="Window start"
          min={0}
          max={max}
          value={startIndex}
          onChange={(event) => {
            const next = Math.min(Number(event.target.value), endIndex);
            const day = days[next];
            if (day) onStart(day);
          }}
        />
        <input
          type="range"
          className="window-range z-10"
          aria-label="Window finish"
          min={0}
          max={max}
          value={endIndex}
          onChange={(event) => {
            const next = Math.max(Number(event.target.value), startIndex);
            const day = days[next];
            if (day) onEnd(day);
          }}
        />
      </div>
      <p className="text-sm text-stone-500">
        {start ? dayLabel(start) : ""} – {end ? dayLabel(end) : ""}
      </p>
    </div>
  );
}

