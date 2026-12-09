import { CONFERENCES, type CompetitionLeague } from "./leagues";
import { conferenceNames, shortConference } from "./present";

/** A team row the matchup picker already receives from GET /teams. */
export type MatchupPickerTeam = {
  id: number;
  name: string;
  age_group: string;
  conference: string;
  tier?: string | null;
};

export type MatchupPickerFilters = {
  league: CompetitionLeague;
  tier: string;
  ageGroup: string;
  /** Used for ECNL and ECNL RL. MLS Next ignores it. */
  conference?: string | null;
  /** Name search inside the division. Blank shows the whole division. */
  query?: string;
};

function storedTier(tier: string | null | undefined): string {
  return tier?.trim() || "ECNL";
}

/**
 * Conference chips for an ECNL or ECNL RL tier.
 * Starts from the same names Tables offers, then adds roster names such as Florida - North.
 * MLS Next has no conference chips.
 */
export function pickerConferences(
  league: CompetitionLeague,
  teams: readonly Pick<MatchupPickerTeam, "tier" | "conference">[],
  tier: string,
): string[] {
  if (league !== "ECNL") return [];
  const known = new Set<string>(CONFERENCES);
  const extras = conferenceNames(
    teams.filter((team) => storedTier(team.tier) === tier).map((team) => team.conference),
  ).filter((name) => !known.has(name));
  return conferenceNames([...CONFERENCES, ...extras]);
}

/** Tier, age, and for ECNL the conference, then the typed name. */
export function filterMatchupTeams<T extends MatchupPickerTeam>(teams: readonly T[], filters: MatchupPickerFilters): T[] {
  const needle = (filters.query ?? "").trim().toLocaleLowerCase();
  const conference = filters.league === "MLS NEXT" ? "" : (filters.conference ?? "").trim();
  return teams.filter((team) => {
    if (storedTier(team.tier) !== filters.tier) return false;
    if (team.age_group !== filters.ageGroup) return false;
    if (conference && shortConference(team.conference) !== conference) return false;
    if (needle && !team.name.toLocaleLowerCase().includes(needle)) return false;
    return true;
  });
}
