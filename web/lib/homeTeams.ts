export type HomeSquad = {
  id: number;
  name: string;
  age_group: string;
  gender: "boys" | "girls";
  tier?: string | null;
};

function compactTier(tier: string | null | undefined): string {
  return (tier ?? "").replace(/[\s-]+/g, "").toUpperCase();
}

/** ECNL Regional League. The chip says RL so it is not read as ECNL. */
export function isRegionalLeague(tier: string | null | undefined): boolean {
  return compactTier(tier) === "ECNLRL";
}

export function homeChipLabel(team: HomeSquad, options?: { name?: boolean }): string {
  const side = team.gender === "girls" ? "Girls" : "Boys";
  const mark = isRegionalLeague(team.tier) ? " RL" : "";
  const base = `${team.age_group} ${side}${mark}`;
  const name = team.name.trim();
  if (options?.name && name) return `${base} · ${name}`;
  return base;
}

/** Match Up reads `league=mls-next` to load MLS teams. Without it, an MLS pair is treated as ECNL and the page stays empty or on Comparing clubs. */
export function homeMatchupHref(teamId: number, opponentId: number, tier: string | null | undefined): string {
  const params = new URLSearchParams({ teamA: String(teamId), teamB: String(opponentId) });
  const compact = (tier ?? "").replace(/[\s_]+/g, "-").toUpperCase();
  if (compact === "MLS-NEXT" || compact === "MLS-NEXT-2") params.set("league", "mls-next");
  return `/head-to-head?${params.toString()}`;
}

/** Saved squads, plus any squad that appears on a game, including ECNL-RL. */
export function homeFilterTeams<T extends HomeSquad>(listed: readonly T[], games: readonly { squad: T }[]): T[] {
  const seen = new Set<number>();
  const teams: T[] = [];
  for (const team of listed) {
    if (seen.has(team.id)) continue;
    seen.add(team.id);
    teams.push(team);
  }
  for (const game of games) {
    if (seen.has(game.squad.id)) continue;
    seen.add(game.squad.id);
    teams.push(game.squad);
  }
  return teams;
}
