import type { LeagueGender } from "./leagues";
import { shortConference } from "./present";

export type TablesDivision = {
  conference: string;
  tier: string;
  age_group: string;
  gender: LeagueGender;
};

/** A favorite or the team on screen. `logo_url` is the club crest from GET /teams. */
export type TablesHeaderTeam = {
  id: number;
  name: string;
  logo_url?: string | null;
  age_group: string;
  conference: string;
  tier?: string | null;
  gender?: string | null;
};

export function tablesDivisionKey(division: TablesDivision): string {
  return `${division.gender}|${division.tier}|${division.conference}|${division.age_group}`;
}

export function tablesDivisionOf(team: TablesHeaderTeam): TablesDivision | null {
  const conference = shortConference(team.conference);
  if (!conference) return null;
  return {
    conference,
    tier: team.tier ?? "ECNL",
    age_group: team.age_group,
    gender: team.gender === "girls" ? "girls" : "boys",
  };
}

function sameDivision(team: TablesHeaderTeam, division: TablesDivision): boolean {
  const next = tablesDivisionOf(team);
  return next != null && tablesDivisionKey(next) === tablesDivisionKey(division);
}

/**
 * Club crest for the Tables title.
 * The selected team wins when that table is on screen.
 * Another favorite's division still uses that favorite. The header does not go blank after the first one.
 */
export function tablesHeaderTeam(
  division: TablesDivision | null,
  selected: TablesHeaderTeam | null | undefined,
  favorites: readonly TablesHeaderTeam[],
): TablesHeaderTeam | null {
  if (!division) return null;
  if (selected && sameDivision(selected, division)) return selected;
  return favorites.find((team) => sameDivision(team, division)) ?? null;
}
