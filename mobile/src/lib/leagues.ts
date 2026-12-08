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

const BIRTH_YEARS = [
  ["U13", "2013"],
  ["U14", "2012"],
  ["U15", "2011"],
  ["U16", "2010-11"],
  ["U17", "2009"],
  ["U18/19", "2008/07"],
] as const;

const MLS_AGES = ["U13", "U14", "U15", "U16", "U17", "U19"] as const;

/** MLS NEXT is the two MLS tiers. Every other value, including a missing tier, stays ECNL. */
export function leagueOfTier(tier: string | null | undefined): CompetitionLeague {
  return tier === "MLS-NEXT" || tier === "MLS-NEXT-2" ? "MLS NEXT" : "ECNL";
}

/** Omitted league is ECNL. Only an explicit MLS choice adds the query. */
export function leagueQuery(league: CompetitionLeague): "mls-next" | undefined {
  return league === "MLS NEXT" ? "mls-next" : undefined;
}

export function tiersFor(league: CompetitionLeague): readonly TierName[] {
  return league === "MLS NEXT" ? MLS_TIERS : TIERS;
}

export function tierLabel(tier: string | null | undefined): string {
  if (tier === "MLS-NEXT") return "League";
  if (tier === "MLS-NEXT-2") return "Academy";
  const text = tier?.trim();
  return text || "ECNL";
}

/**
 * Names a stored tier on a division chip.
 * Keys are ECNL, ECNL-RL, MLS-NEXT, and MLS-NEXT-2. Anything else stays ECNL.
 */
export function tableLeagueLabel(tier: string | null | undefined): string {
  const compact = (tier ?? "").replace(/[\s_-]+/g, "").toUpperCase();
  if (compact === "ECNLRL") return "ECNL RL";
  if (compact === "MLSNEXT") return "MLS Next";
  if (compact === "MLSNEXT2") return "Academy";
  return "ECNL";
}

/**
 * Saved favorite row. Sex, age, and the club or full team name, then the league
 * written out: ECNL, ECNL RL, MLS Next, or Academy. Never the bare word League.
 */
export function favoriteSlotLabel(team: {
  name?: string | null;
  age_group?: string | null;
  gender?: "boys" | "girls" | null;
  tier?: string | null;
}): string {
  const sex = team.gender === "girls" ? "G" : team.gender === "boys" ? "B" : "";
  const age = (team.age_group ?? "").trim();
  const name = (team.name ?? "").replace(/\s+/g, " ").trim();
  const who = [sex, age, name].filter(Boolean).join(" ");
  const league = tableLeagueLabel(team.tier);
  return who ? `${who} · ${league}` : league;
}

/** Division filter chip. League, then age, then conference: "ECNL U13 Florida". */
export function divisionChipLabel(division: {
  tier?: string | null;
  age_group?: string | null;
  conference?: string | null;
}): string {
  const age = (division.age_group ?? "").trim();
  const conference = (division.conference ?? "").trim();
  return [tableLeagueLabel(division.tier), age, conference].filter(Boolean).join(" ");
}

export function ageGroupsFor(gender: LeagueGender, league: CompetitionLeague = "ECNL") {
  if (league === "MLS NEXT") return MLS_AGES.map((value) => ({ value, label: value }));
  const prefix = gender === "girls" ? "G" : "B";
  return BIRTH_YEARS.map(([value, year]) => ({ value, label: `${value} / ${prefix}${year}` }));
}

export const AGE_GROUPS = ageGroupsFor("boys");

export const PLAYOFF_SPOTS = 4;

export type TeamQuery = {
  q?: string;
  gender?: LeagueGender;
  ageGroup?: string;
  tier?: string;
  ids?: number[];
  league?: "mls-next";
};

/** Query string for GET /teams. `league` is sent only for an MLS search with no ids. */
export function teamsQuery(options?: TeamQuery): string {
  const params = new URLSearchParams();
  if (options?.q?.trim()) params.set("q", options.q.trim());
  if (options?.ageGroup) params.set("age_group", options.ageGroup);
  if (options?.ids?.length) params.set("ids", options.ids.join(","));
  if (options?.gender) params.set("gender", options.gender);
  if (!options?.ids?.length && options?.league === "mls-next") params.set("league", "mls-next");
  return params.toString();
}

/** Query string for GET /clubs. `all=true` stays on every call. */
export function clubsQuery(q?: string, league?: "mls-next"): string {
  const params = new URLSearchParams();
  if (q?.trim()) params.set("q", q.trim());
  params.set("all", "true");
  if (league === "mls-next") params.set("league", "mls-next");
  return params.toString();
}

function standingsLeague(tier: string, params: URLSearchParams): void {
  const league = leagueQuery(leagueOfTier(tier));
  if (league) params.set("league", league);
}

/** Query string for GET /standings. MLS tiers add league=mls-next. */
export function standingsQuery(conference: string, tier: string, ageGroup: string, gender: LeagueGender): string {
  const params = new URLSearchParams({ conference, tier, age_group: ageGroup, gender, mode: "official" });
  standingsLeague(tier, params);
  return params.toString();
}

/** Query string for GET /standings/predicted. MLS tiers add league=mls-next. */
export function predictedQuery(conference: string, tier: string, ageGroup: string, gender: LeagueGender): string {
  const params = new URLSearchParams({ conference, tier, age_group: ageGroup, gender });
  standingsLeague(tier, params);
  return params.toString();
}
