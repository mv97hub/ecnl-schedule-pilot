export type RecentGameSource = {
  id: number;
  startsAt: string;
  status: string;
  side: "home" | "away";
  homeScore: number | null;
  awayScore: number | null;
  result: "W" | "L" | "D" | null;
  venueName: string;
  city: string;
  state: string;
  fieldName: string | null;
  opponentName: string;
  squadLabel: string;
  competitionKind?: string | null;
};

export type RecentChip = {
  id: number;
  startsAt: string;
  score: string;
  result: "W" | "D" | "L";
  matchup: string;
  fieldLine: string;
  venueName: string;
  city: string;
  state: string;
  competitionKind?: string | null;
};

/** Drop a published trailing dash so the chip names the club. */
export function clubOpponentName(name: string): string {
  return name.replace(/\s+-\s*$/, "").trim();
}

function played(game: RecentGameSource): game is RecentGameSource & { result: "W" | "D" | "L"; homeScore: number; awayScore: number } {
  return (
    game.status === "COMPLETED" &&
    game.homeScore != null &&
    game.awayScore != null &&
    (game.result === "W" || game.result === "D" || game.result === "L")
  );
}

/**
 * The three most recently played games, newest first.
 * A game counts when it is completed and has a score. The calendar window does not.
 */
export function lastPlayedChips(games: readonly RecentGameSource[], limit = 3): RecentChip[] {
  const finished = games.filter(played);
  finished.sort((left, right) => right.startsAt.localeCompare(left.startsAt) || right.id - left.id);
  const seen = new Set<number>();
  const chips: RecentChip[] = [];
  for (const game of finished) {
    if (seen.has(game.id)) continue;
    seen.add(game.id);
    const goalsFor = game.side === "home" ? game.homeScore : game.awayScore;
    const goalsAgainst = game.side === "home" ? game.awayScore : game.homeScore;
    const venue = game.venueName.trim();
    const field = game.fieldName?.trim();
    chips.push({
      id: game.id,
      startsAt: game.startsAt,
      score: `${goalsFor}\u2013${goalsAgainst}`,
      result: game.result,
      matchup: `${game.squadLabel} ${game.side === "home" ? "vs" : "at"} ${clubOpponentName(game.opponentName)}`,
      fieldLine: field ? `${venue} · ${field}` : venue,
      venueName: venue,
      city: game.city,
      state: game.state,
      competitionKind: game.competitionKind,
    });
    if (chips.length >= limit) break;
  }
  return chips;
}
