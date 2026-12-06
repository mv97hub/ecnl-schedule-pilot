export const TIERS = ["ECNL", "ECNL-RL"] as const;
export const MLS_TIERS = ["MLS-NEXT", "MLS-NEXT-2"] as const;
export type TierName = (typeof TIERS)[number] | (typeof MLS_TIERS)[number];
export type CompetitionLeague = "ECNL" | "MLS NEXT";

export const CONFERENCES = [
  "Southeast",
  "Florida",
  "Far West",
  "Heartland",
  "Mid-America",
  "Mid-Atlantic",
  "Midwest",
  "Mountain",
  "New England",
  "North Atlantic",
  "Northern Cal",
  "Northwest",
  "Ohio Valley",
  "Southwest",
  "Texas",
] as const;

export type LeagueGender = "boys" | "girls";

export function parseLeagueGender(value: string | null | undefined): LeagueGender | null {
  if (value === "girls") return "girls";
  if (value === "boys") return "boys";
  return null;
}

const BIRTH_YEARS = [
  ["U13", "2013"],
  ["U14", "2012"],
  ["U15", "2011"],
  ["U16", "2010-11"],
  ["U17", "2009"],
  ["U18/19", "2008/07"],
] as const;

const MLS_AGES = ["U13", "U14", "U15", "U16", "U17", "U19"] as const;

export function parseCompetition(value: string | null | undefined): CompetitionLeague {
  return value === "mls-next" || value === "MLS NEXT" ? "MLS NEXT" : "ECNL";
}

export function leagueQuery(league: CompetitionLeague): "mls-next" | undefined {
  return league === "MLS NEXT" ? "mls-next" : undefined;
}

export function storedTier(tier: string | null | undefined): TierName {
  if (tier === "ECNL" || tier === "ECNL-RL" || tier === "MLS-NEXT" || tier === "MLS-NEXT-2") return tier;
  return "ECNL";
}

export function tiersFor(league: CompetitionLeague): readonly TierName[] {
  return league === "MLS NEXT" ? MLS_TIERS : TIERS;
}

export function tierLabel(tier: string): string {
  if (tier === "MLS-NEXT") return "League";
  if (tier === "MLS-NEXT-2") return "Academy";
  return tier;
}

export function ageGroupsFor(gender: LeagueGender, league: CompetitionLeague = "ECNL") {
  if (league === "MLS NEXT") return MLS_AGES.map((value) => ({ value, label: value }));
  const prefix = gender === "girls" ? "G" : "B";
  return BIRTH_YEARS.map(([value, year]) => ({ value, label: `${value} / ${prefix}${year}` }));
}

export const AGE_GROUPS = ageGroupsFor("boys");

export const PLAYOFF_SPOTS = 4;
