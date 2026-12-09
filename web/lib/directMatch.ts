import type { DirectMatch } from "@/lib/types";

function calendarDate(iso: string): string {
  const [year, month, day] = iso.split("-").map(Number);
  if (!year || !month || !day) return iso;
  return new Date(year, month - 1, day).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}

function played(game: DirectMatch, teamAId: number): boolean {
  if (game.status !== "COMPLETED" || game.home_score == null || game.away_score == null) return false;
  return game.home_team_id === teamAId || game.away_team_id === teamAId;
}

/** The newest completed meeting that has a recorded score. Scheduled games and missing scores are skipped. */
export function previousDirectMatch(games: readonly DirectMatch[], teamAId: number): DirectMatch | null {
  const past = games.filter((game) => played(game, teamAId));
  past.sort(
    (left, right) =>
      right.date.localeCompare(left.date) ||
      (right.kickoff_time ?? "").localeCompare(left.kickoff_time ?? "") ||
      right.game_id - left.game_id,
  );
  return past[0] ?? null;
}

/** Team A (the left crest) goals, then team B. Returns null when the meeting has no real score. */
export function previousMatchLabel(game: DirectMatch, teamAId: number): string | null {
  if (!played(game, teamAId) || game.home_score == null || game.away_score == null) return null;
  const teamAHome = game.home_team_id === teamAId;
  const left = teamAHome ? game.home_score : game.away_score;
  const right = teamAHome ? game.away_score : game.home_score;
  return `Last match · ${calendarDate(game.date)} · ${left}\u2013${right}`;
}
