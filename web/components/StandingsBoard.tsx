"use client";

import { LoaderCircle } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";

import { GenderPills } from "@/components/GenderPills";
import { ProjectedBoard } from "@/components/ProjectedBoard";
import { ResultMark } from "@/components/ResultMark";
import { fetchStandings, fetchTeams } from "@/lib/api";
import { PLAYOFF_SPOTS, ageGroupsFor, divisionChipLabel, leagueQuery, parseCompetition, parseLeagueGender, storedTier, tableLeagueLabel, tiersFor, type CompetitionLeague, type LeagueGender, type TierName } from "@/lib/leagues";
import { rememberedSquad, shortConference } from "@/lib/selection";
import type { StandingRow, StandingsMode, Team } from "@/lib/types";

function StandingMark({ name, src }: { name: string; src?: string | null }) {
  const [failed, setFailed] = useState(false);
  const url = src && !failed ? src : null;
  const initials = name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? "")
    .join("");
  return (
    <span className="inline-flex size-7 shrink-0 items-center justify-center overflow-hidden rounded-full bg-stone-200 text-[11px] font-semibold text-ink" data-club-mark={url ? "logo" : "placeholder"}>
      {url ? <img src={url} alt="" className="size-full object-contain" onError={() => setFailed(true)} /> : initials || "?"}
    </span>
  );
}

const AGES = new Set(["U13", "U14", "U15", "U16", "U17", "U18/19"]);
const MLS_AGES = new Set(["U13", "U14", "U15", "U16", "U17", "U19"]);

type BoardView = "current" | "projected";

type StandingsFilters = {
  conference: string;
  tier: TierName;
  ageGroup: string;
  mode: StandingsMode;
  view: BoardView;
  gender: LeagueGender;
  league: CompetitionLeague;
  team: number | null;
};

function readQuery(params: URLSearchParams) {
  const league = parseCompetition(params.get("league"));
  const ages = league === "MLS NEXT" ? MLS_AGES : AGES;
  const age = params.get("age_group");
  const team = Number(params.get("team"));
  const tier: TierName =
    league === "MLS NEXT" ? (params.get("tier") === "MLS-NEXT-2" ? "MLS-NEXT-2" : "MLS-NEXT") : params.get("tier") === "ECNL-RL" ? "ECNL-RL" : "ECNL";
  return {
    conference: params.get("conference") ?? "",
    tier,
    ageGroup: age && ages.has(age) ? age : "U13",
    mode: params.get("mode") === "calculated" ? "calculated" : "official",
    view: params.get("view") === "projected" ? "projected" : "current",
    team: Number.isInteger(team) && team > 0 ? team : null,
    gender: parseLeagueGender(params.get("gender")),
    league,
  } as const;
}

function conferencesFor(teams: Team[], tier: TierName): string[] {
  return [...new Set(teams.filter((team) => storedTier(team.tier) === tier).map((team) => shortConference(team.conference)).filter(Boolean))].sort((a, b) => a.localeCompare(b));
}

function standingsSearch(filters: StandingsFilters): string {
  const params = new URLSearchParams();
  params.set("conference", filters.conference);
  params.set("tier", filters.tier);
  params.set("age_group", filters.ageGroup);
  params.set("mode", filters.mode);
  params.set("gender", filters.gender);
  params.set("view", filters.view === "projected" ? "projected" : "current");
  if (filters.league === "MLS NEXT") params.set("league", "mls-next");
  if (filters.team != null) params.set("team", String(filters.team));
  return params.toString();
}

function viewMatches(params: URLSearchParams, view: BoardView): boolean {
  const raw = params.get("view");
  if (view === "projected") return raw === "projected";
  return raw == null || raw === "current";
}

function queryMatches(params: URLSearchParams, filters: StandingsFilters): boolean {
  const team = filters.team == null ? null : String(filters.team);
  return (
    params.get("conference") === filters.conference &&
    params.get("tier") === filters.tier &&
    params.get("age_group") === filters.ageGroup &&
    params.get("mode") === filters.mode &&
    params.get("gender") === filters.gender &&
    parseCompetition(params.get("league")) === filters.league &&
    viewMatches(params, filters.view) &&
    (params.get("team") ?? null) === team
  );
}

function resolveFilters(params: URLSearchParams, teams: Team[], gender: LeagueGender, userSwitched: boolean): { filters: StandingsFilters; history: "push" | "replace" | "none" } | null {
  const read = readQuery(params);
  let conference = read.conference;
  let tier: TierName = read.tier;
  let ageGroup = read.ageGroup;
  const mode = read.mode;
  const view = read.view;
  let team = userSwitched ? null : read.team;

  if (!params.has("conference")) {
    const remembered = rememberedSquad();
    const usable = remembered && remembered.gender === gender ? remembered : null;
    const sameLeague =
      usable != null &&
      (read.league === "MLS NEXT" ? usable.tier === "MLS-NEXT" || usable.tier === "MLS-NEXT-2" : usable.tier === "ECNL" || usable.tier === "ECNL-RL");
    if (usable && sameLeague) {
      conference = usable.conference;
      tier = usable.tier;
      ageGroup = (read.league === "MLS NEXT" ? MLS_AGES : AGES).has(usable.ageGroup) ? usable.ageGroup : ageGroup;
      if (team == null) team = usable.id;
    } else if (!conference && read.league !== "MLS NEXT") {
      conference = "Southeast";
    }
  }

  const options = conferencesFor(teams, tier);
  if (options.length === 0) return null;
  if (!options.includes(conference)) conference = options[0];

  const filters: StandingsFilters = { conference, tier, ageGroup, mode, view, gender, league: read.league, team };
  if (queryMatches(params, filters)) return { filters, history: "none" };
  return { filters, history: userSwitched ? "push" : "replace" };
}

export function StandingsBoard() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [gender, setGender] = useState<LeagueGender>(() => parseLeagueGender(searchParams.get("gender")) ?? "boys");
  const [genderReady, setGenderReady] = useState(false);
  const competition = parseCompetition(searchParams.get("league"));
  const ages = ageGroupsFor(gender, competition);
  const [leagueTeams, setLeagueTeams] = useState<Team[]>([]);
  const [loadedGender, setLoadedGender] = useState<LeagueGender | null>(null);
  const [loadedLeague, setLoadedLeague] = useState<CompetitionLeague | null>(null);
  const [applied, setApplied] = useState<StandingsFilters | null>(null);
  const [rows, setRows] = useState<StandingRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const seenGender = useRef<LeagueGender | null>(null);
  const userSwitchRef = useRef(false);
  const urlGenderRef = useRef<LeagueGender | null | undefined>(undefined);
  const navId = useRef(0);
  const teamsReady = genderReady && loadedGender === gender && loadedLeague === competition;
  const roster = useMemo(() => (teamsReady ? leagueTeams : []), [teamsReady, leagueTeams]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const fromUrl = parseLeagueGender(params.get("gender"));
    if (fromUrl) setGender(fromUrl);
    else if (!params.has("conference")) {
      const memory = rememberedSquad();
      if (memory) setGender(memory.gender);
    }
    setGenderReady(true);
  }, []);

  const urlGender = parseLeagueGender(searchParams.get("gender"));
  useEffect(() => {
    if (!genderReady) return;
    if (urlGenderRef.current === undefined) {
      urlGenderRef.current = urlGender;
      return;
    }
    if (urlGenderRef.current === urlGender) return;
    urlGenderRef.current = urlGender;
    if (urlGender && urlGender !== gender) {
      userSwitchRef.current = false;
      setGender(urlGender);
    }
  }, [urlGender, genderReady, gender]);

  useEffect(() => {
    if (!genderReady) return;
    let cancelled = false;
    fetchTeams(undefined, gender, leagueQuery(competition))
      .then((teams: Team[]) => {
        if (cancelled) return;
        setLeagueTeams(teams);
        setLoadedGender(gender);
        setLoadedLeague(competition);
      })
      .catch(() => {
        if (cancelled) return;
        setLeagueTeams([]);
        setLoadedGender(gender);
        setLoadedLeague(competition);
      });
    return () => {
      cancelled = true;
    };
  }, [genderReady, gender, competition]);

  useEffect(() => {
    if (!teamsReady) return;
    const previousGender = seenGender.current;
    const genderChanged = previousGender != null && previousGender !== gender;
    seenGender.current = gender;
    const userSwitched = genderChanged && userSwitchRef.current;
    userSwitchRef.current = false;
    const claimState = { settled: false };
    const read = readQuery(searchParams);

    if (!userSwitched && read.gender && read.gender !== gender) return;

    const resolved = resolveFilters(searchParams, roster, gender, userSwitched);
    if (!resolved) {
      claimState.settled = true;
      setApplied(null);
      setRows([]);
      setLoading(false);
      return;
    }

    const query = standingsSearch(resolved.filters);
    setApplied((current) => (current && standingsSearch(current) === query ? current : resolved.filters));
    claimState.settled = true;
    const attempt = { request: 0, committed: false };
    if (resolved.history !== "none") {
      attempt.request = ++navId.current;
      const href = `/standings?${query}`;
      queueMicrotask(() => {
        if (navId.current !== attempt.request || window.location.pathname !== "/standings") return;
        attempt.committed = true;
        if (resolved.history === "push") router.push(href, { scroll: false });
        else router.replace(href, { scroll: false });
      });
    }

    return () => {
      if (!claimState.settled || (attempt.request !== 0 && !attempt.committed)) {
        if (attempt.request !== 0 && !attempt.committed) navId.current += 1;
        seenGender.current = previousGender;
        if (userSwitched) userSwitchRef.current = true;
      }
    };
  }, [teamsReady, gender, roster, searchParams, router]);

  useEffect(() => {
    if (!applied?.conference || applied.view === "projected") return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    fetchStandings(applied.conference, applied.tier, applied.ageGroup, applied.mode, applied.gender)
      .then((data) => {
        if (!cancelled) setRows(data);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : "Failed to load standings");
        setRows([]);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [applied]);

  const conferenceOptions = useMemo(() => conferencesFor(roster, applied?.tier ?? "ECNL"), [roster, applied?.tier]);
  const logoById = useMemo(() => {
    const logos = new Map<number, string>();
    for (const team of roster) {
      const logo = team.logo_url?.trim();
      if (logo) logos.set(team.id, logo);
    }
    return logos;
  }, [roster]);
  const read = readQuery(searchParams);
  const view = applied ?? {
    conference: read.conference || "Southeast",
    tier: read.tier,
    ageGroup: read.ageGroup,
    mode: read.mode,
    view: read.view,
    gender,
    league: read.league,
    team: read.team,
  };
  const projected = view.view === "projected";

  function chooseGender(next: LeagueGender) {
    if (next === gender) return;
    userSwitchRef.current = true;
    setApplied(null);
    setRows([]);
    setLoading(true);
    setError(null);
    setGender(next);
  }

  function update(patch: Partial<StandingsFilters>) {
    const current = applied ?? view;
    let next: StandingsFilters = { ...current, ...patch, gender };
    if (patch.league && patch.league !== current.league) {
      next = { ...next, tier: tiersFor(patch.league)[0], ageGroup: ageGroupsFor(gender, patch.league)[0].value, conference: "" };
    }
    if (patch.tier || patch.league) {
      const options = conferencesFor(roster, next.tier);
      if (options.length > 0 && !options.includes(next.conference)) next = { ...next, conference: options[0] };
    }
    if (queryMatches(searchParams, next)) return;
    setLoading(next.view !== "projected");
    setError(null);
    setApplied(next);
    const query = standingsSearch(next);
    navId.current += 1;
    router.push(`/standings?${query}`, { scroll: false });
  }

  return (
    <div className="min-h-full bg-bone">
      <main className="mx-auto max-w-6xl px-6 py-8">
        <h1 className="text-3xl font-semibold tracking-tight text-slate-900">Standings</h1>
        {projected ? null : (
          <p className="mt-1 text-sm text-slate-500">
            {view.league === "MLS NEXT"
              ? "Published points when the feed includes them. Otherwise the record from completed league games."
              : "Sorted by points per game, then goal difference and goals for."}
          </p>
        )}

        <div className="mt-6 inline-flex items-center gap-0.5 rounded-lg bg-white p-1 ring-1 ring-stone-200" role="group" aria-label="Current or projected">
          {([
            ["current", "Current"],
            ["projected", "Projected"],
          ] as const).map(([value, label]) => {
            const selected = view.view === value;
            return (
              <button
                key={value}
                type="button"
                aria-pressed={selected}
                onClick={() => {
                  if (selected) return;
                  update({ view: value });
                }}
                className={`rounded-md px-4 py-1.5 text-sm font-semibold ${selected ? "bg-navy text-bone shadow-sm" : "text-slate-600 hover:bg-stone-50"}`}
              >
                {label}
              </button>
            );
          })}
        </div>

        <div className={`mt-4 grid gap-3 sm:grid-cols-2 ${projected ? "lg:grid-cols-5" : "lg:grid-cols-6"}`}>
          <div className="text-sm font-medium text-slate-700">
            <span className="block">League</span>
            <select
              aria-label="League"
              value={view.league}
              onChange={(event) => {
                const next = parseCompetition(event.target.value);
                if (next === view.league) return;
                update({ league: next });
              }}
              className="mt-1 h-11 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm"
            >
              <option value="ECNL">ECNL</option>
              <option value="MLS NEXT">MLS NEXT</option>
            </select>
          </div>
          <div className="text-sm font-medium text-slate-700">
            <span className="block">Gender</span>
            <div className="mt-1">
              <GenderPills gender={gender} onChange={chooseGender} disabled={!genderReady} />
            </div>
          </div>
          <label className="text-sm font-medium text-slate-700">
            Tier
            <select
              aria-label="Tier"
              value={view.tier}
              onChange={(event) => {
                const next = storedTier(event.target.value);
                if (next === view.tier) return;
                update({ tier: next });
              }}
              className="mt-1 h-11 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm"
            >
              {tiersFor(view.league).map((item) => (
                <option key={item} value={item}>
                  {tableLeagueLabel(item)}
                </option>
              ))}
            </select>
          </label>
          <label className="text-sm font-medium text-slate-700">
            Conference
            <select
              aria-label="Conference"
              value={view.conference}
              onChange={(event) => {
                if (event.target.value === view.conference) return;
                update({ conference: event.target.value });
              }}
              className="mt-1 h-11 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm"
            >
              {conferenceOptions.map((item) => (
                <option key={item}>{item}</option>
              ))}
            </select>
          </label>
          <label className="text-sm font-medium text-slate-700">
            Age group
            <select
              aria-label="Age group"
              value={view.ageGroup}
              onChange={(event) => {
                if (event.target.value === view.ageGroup) return;
                update({ ageGroup: event.target.value });
              }}
              className="mt-1 h-11 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm"
            >
              {ages.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </select>
          </label>
          {projected ? null : (
            <label className="text-sm font-medium text-slate-700">
              Table
              <select
                aria-label="Table source"
                value={view.mode}
                onChange={(event) => {
                  const next = event.target.value === "calculated" ? "calculated" : "official";
                  if (next === view.mode) return;
                  update({ mode: next });
                }}
                className="mt-1 h-11 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm"
              >
                <option value="official">Official</option>
                <option value="calculated">From played games</option>
              </select>
            </label>
          )}
        </div>

        {projected || view.league === "MLS NEXT" ? null : <p className="mt-4 text-xs text-stone-500">A bar on the left marks the top {PLAYOFF_SPOTS} playoff spots.</p>}

        {!projected && error && <p className="mt-4 rounded-xl border border-stone-300 bg-stone-50 px-4 py-3 text-sm text-ink">{error}</p>}

        {projected && applied ? (
          <ProjectedBoard
            key={`${applied.conference}|${applied.tier}|${applied.ageGroup}|${applied.gender}`}
            filters={{
              conference: applied.conference,
              tier: applied.tier,
              ageGroup: applied.ageGroup,
              gender: applied.gender,
              team: applied.team,
            }}
          />
        ) : !applied && !loading ? (
          <div className="mt-6 rounded-2xl border border-dashed border-slate-300 bg-white px-6 py-16 text-center text-slate-500">
            No table for this tier yet.
          </div>
        ) : loading || !applied ? (
          <div className="mt-6 flex items-center justify-center gap-2 rounded-2xl border border-dashed border-slate-300 bg-white py-16 text-slate-500">
            <LoaderCircle className="size-4 animate-spin" />
            {projected ? "Loading projected standings" : "Loading standings"}
          </div>
        ) : rows.length === 0 ? (
          <div className="mt-6 rounded-2xl border border-dashed border-slate-300 bg-white px-6 py-16 text-center text-slate-500">
            No {view.mode === "official" ? "official" : "played"} table for {divisionChipLabel({ tier: view.tier, age_group: view.ageGroup, conference: view.conference })} yet.
          </div>
        ) : (
          <div className="mt-4 overflow-x-auto rounded-2xl border border-stone-200 bg-white shadow-sm">
            <table className="min-w-[880px] w-full text-left text-sm tabular-nums">
              <thead className="bg-stone-50 text-xs font-medium uppercase tracking-[0.14em] text-stone-500">
                <tr>
                  {["Rank", "Club / Team", "GP", "W-L-D", "GF", "GA", "GD", "PTS", "PPG", "Form", "H2H"].map((heading) => (
                    <th key={heading} scope="col" className="px-4 py-3 font-medium">
                      {heading}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => {
                  const qualifying = view.league !== "MLS NEXT" && row.rank <= PLAYOFF_SPOTS;
                  const selected = view.team != null && row.team_id === view.team;
                  const diff = row.goal_diff > 0 ? `+${row.goal_diff}` : String(row.goal_diff);
                  const logo = row.team_id == null ? null : logoById.get(row.team_id);
                  return (
                    <tr
                      key={`${row.rank}-${row.team_name}`}
                      data-selected={selected ? "true" : undefined}
                      className={`border-l-4 ${qualifying ? "border-l-gold" : "border-l-transparent"} ${selected ? "bg-gold-soft" : "bg-white"}`}
                    >
                      <td className="px-4 py-4 text-stone-500">{row.rank}</td>
                      <td className="px-4 py-4 font-medium text-navy">
                        <div className="flex min-w-0 items-center gap-2">
                          <StandingMark name={row.team_name} src={logo} />
                          {row.team_id == null ? (
                            <span className="min-w-0">{row.team_name}</span>
                          ) : (
                            <Link href={`/?team=${row.team_id}`} className="min-w-0 underline-offset-4 hover:underline">
                              {row.team_name}
                            </Link>
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-4 text-ink">{row.games_played}</td>
                      <td className="px-4 py-4 text-ink">
                        {row.wins}-{row.losses}-{row.draws}
                      </td>
                      <td className="px-4 py-4 text-ink">{row.goals_for}</td>
                      <td className="px-4 py-4 text-ink">{row.goals_against}</td>
                      <td className="px-4 py-4 text-ink">{diff}</td>
                      <td className="px-4 py-4 text-ink">{row.points}</td>
                      <td className="px-4 py-4 font-semibold text-navy">{row.points_per_game.toFixed(2)}</td>
                      <td className="px-4 py-4">
                        <div className="flex gap-1" aria-label={`Form for ${row.team_name}`}>
                          {(row.form ?? []).map((mark, index) => (
                            <ResultMark key={`${row.team_name}-${index}`} kind={mark} title={`${row.team_name} ${mark}`} />
                          ))}
                        </div>
                      </td>
                      <td className="px-4 py-4">
                        {view.team != null && row.team_id != null && row.team_id !== view.team ? (
                          <Link
                            href={`/head-to-head?teamA=${view.team}&teamB=${row.team_id}${view.gender === "girls" ? "&gender=girls" : ""}`}
                            className="text-xs font-medium text-navy underline-offset-4 hover:underline"
                          >
                            Compare
                          </Link>
                        ) : (
                          <span className="text-stone-300">—</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </main>
    </div>
  );
}
