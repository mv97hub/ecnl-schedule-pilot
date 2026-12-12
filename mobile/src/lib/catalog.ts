import type { TeamQuery } from "./leagues.ts";
import type { ClubListItem, Team } from "./types.ts";

const MLS_TIERS = new Set(["MLS-NEXT", "MLS-NEXT-2"]);

/**
 * One club list and one team list for this phone process.
 * Search and pickers filter these arrays. A schedule or score refresh does not
 * clear them. The next time the process starts, it loads a new copy.
 */
export const TEAM_CATALOG_KEY = "team-catalog";
export const CLUB_CATALOG_KEY = "club-catalog";

export type ClubCatalog = {
  ecnl: ClubListItem[];
  mls: ClubListItem[];
};

export type ClubSearchRow = ClubListItem & { league: "ECNL" | "MLS NEXT" };

type Slot<T> = {
  value: T | null;
  flight: Promise<T> | null;
};

function createCache<T>(): { load: (download: () => Promise<T>) => Promise<T>; reset: () => void } {
  const slot: Slot<T> = { value: null, flight: null };
  return {
    reset() {
      slot.value = null;
      slot.flight = null;
    },
    load(download) {
      if (slot.value) return Promise.resolve(slot.value);
      if (!slot.flight) {
        const box: { flight: Promise<T> | null } = { flight: null };
        let started: Promise<T>;
        try {
          started = Promise.resolve(download());
        } catch (error) {
          started = Promise.reject(error);
        }
        box.flight = started.then(
          (value) => {
            slot.value = value;
            if (slot.flight === box.flight) slot.flight = null;
            return value;
          },
          (error: unknown) => {
            if (slot.flight === box.flight) slot.flight = null;
            throw error;
          },
        );
        slot.flight = box.flight;
      }
      return slot.flight;
    },
  };
}

const teamCache = createCache<Team[]>();
const clubCache = createCache<ClubCatalog>();

/** Drop the process copy. Tests use this so cases do not leak. */
export function resetCatalogCache(): void {
  teamCache.reset();
  clubCache.reset();
}

/** The team list for this process. A second caller waits on the download already running. */
export function loadTeamCatalog(download: () => Promise<Team[]>): Promise<Team[]> {
  return teamCache.load(download);
}

/** The club list for this process. A second caller waits on the download already running. */
export function loadClubCatalog(download: () => Promise<ClubCatalog>): Promise<ClubCatalog> {
  return clubCache.load(download);
}

/** Join the gender and league lists. The first copy of an id wins, and every field stays. */
export function mergeTeamLists(groups: readonly (readonly Team[])[]): Team[] {
  const seen = new Set<number>();
  const rows: Team[] = [];
  for (const group of groups) {
    for (const row of group) {
      if (seen.has(row.id)) continue;
      seen.add(row.id);
      rows.push(row);
    }
  }
  return rows;
}

function rowGender(team: Team): "boys" | "girls" {
  return team.gender === "girls" ? "girls" : "boys";
}

function rowLeague(team: Team): "ecnl" | "mls-next" {
  if (team.league === "mls-next" || team.league === "ecnl") return team.league;
  return MLS_TIERS.has(team.tier ?? "") ? "mls-next" : "ecnl";
}

function teamsByIds(teams: readonly Team[], options: TeamQuery): Team[] {
  const byId = new Map(teams.map((team) => [team.id, team]));
  const seen = new Set<number>();
  const needle = options.q?.trim().toLowerCase() ?? "";
  const rows: Team[] = [];
  for (const id of options.ids ?? []) {
    if (seen.has(id)) continue;
    seen.add(id);
    const team = byId.get(id);
    if (!team) continue;
    if (options.gender && rowGender(team) !== options.gender) continue;
    if (options.ageGroup && team.age_group !== options.ageGroup) continue;
    if (needle && !team.name.toLowerCase().includes(needle)) continue;
    rows.push(team);
  }
  return rows;
}

function teamsByFilters(teams: readonly Team[], options: TeamQuery | undefined): Team[] {
  const mls = options?.league === "mls-next";
  const gender = options?.gender ?? "boys";
  const needle = options?.q?.trim().toLowerCase() ?? "";
  const age = options?.ageGroup;
  return teams.filter((team) => {
    if (rowGender(team) !== gender) return false;
    if ((rowLeague(team) === "mls-next") !== mls) return false;
    if (age && team.age_group !== age) return false;
    if (needle && !team.name.toLowerCase().includes(needle)) return false;
    return true;
  });
}

/** Same rows GET /teams would return for this filter, taken from the process list. */
export function filterTeamCatalog(teams: readonly Team[], options?: TeamQuery): Team[] {
  const narrowed = options?.ids?.length ? teamsByIds(teams, options) : teamsByFilters(teams, options);
  if (!options?.tier) return narrowed;
  return narrowed.filter((row) => (row.tier ?? "ECNL") === options.tier);
}

function clubNameMatches(name: string, needle: string): boolean {
  const foldedName = name.toLowerCase();
  const foldedNeedle = needle.toLowerCase();
  if (foldedName.includes(foldedNeedle)) return true;
  const words = foldedNeedle.split(/\s+/).filter(Boolean);
  if (words.length < 2) return false;
  const nameWords = foldedName.split(/\s+/).filter(Boolean);
  let start = 0;
  for (const word of words) {
    const index = nameWords.indexOf(word, start);
    if (index < 0) return false;
    start = index + 1;
  }
  return true;
}

function compareText(left: string, right: string): number {
  if (left < right) return -1;
  if (left > right) return 1;
  return 0;
}

/** An empty query keeps the downloaded order. A name narrows it and sorts by name, then id. */
export function filterClubs(clubs: readonly ClubListItem[], q?: string): ClubListItem[] {
  const needle = q?.trim() ?? "";
  if (!needle) return clubs.slice();
  return clubs
    .filter((club) => clubNameMatches(club.name, needle))
    .sort(
      (left, right) =>
        compareText(left.name.toLowerCase(), right.name.toLowerCase()) || compareText(String(left.id), String(right.id)),
    );
}

/**
 * An empty query stays the ECNL club list. A typed name also includes MLS NEXT
 * and tags each row with the list that held it.
 */
export function clubChoices(catalog: ClubCatalog | null | undefined, q?: string): ClubSearchRow[] {
  if (!catalog) return [];
  const needle = q?.trim() ?? "";
  if (!needle) return catalog.ecnl.map((item) => ({ ...item, league: "ECNL" as const }));
  return [
    ...filterClubs(catalog.ecnl, needle).map((item) => ({ ...item, league: "ECNL" as const })),
    ...filterClubs(catalog.mls, needle).map((item) => ({ ...item, league: "MLS NEXT" as const })),
  ].sort(
    (left, right) =>
      left.name.localeCompare(right.name) || left.league.localeCompare(right.league) || String(left.id).localeCompare(String(right.id)),
  );
}
