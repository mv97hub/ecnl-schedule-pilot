import type { CompetitionKind, EventFilter } from "./types.ts";

const WORDS: Record<string, string> = {
  showcase: "Showcase",
  tournament: "Tournament",
  playoff: "Playoff",
};

const KINDS = new Set<CompetitionKind>(["conference", "showcase", "tournament", "playoff"]);

export const EVENT_FILTERS: { id: EventFilter; label: string }[] = [
  { id: "all", label: "All events" },
  { id: "conference", label: "Conference" },
  { id: "showcase", label: "Showcases" },
  { id: "tournament", label: "Tournaments" },
  { id: "playoff", label: "Playoffs" },
];

/**
 * Showcase, tournament, and playoff come from competition_kind.
 * A missing or unknown value is a conference game. Venue type is not a kind.
 */
export function eventKind(game: { competition_kind?: string | null }): CompetitionKind {
  const kind = (game.competition_kind || "").trim().toLowerCase();
  if (KINDS.has(kind as CompetitionKind)) return kind as CompetitionKind;
  return "conference";
}

export function kindWord(kind: string | null | undefined): string | null {
  if (!kind) return null;
  return WORDS[kind.trim().toLowerCase()] ?? null;
}

/** Home or Away for a conference game. The national kind word otherwise. */
export function schedulePlace(game: { side: "home" | "away"; competition_kind?: string | null }): string {
  return kindWord(eventKind(game)) ?? (game.side === "home" ? "Home" : "Away");
}

/**
 * Direct meetings keep Home, Away, or Showcase when the kind is missing or conference.
 * A stored national kind replaces that Showcase label.
 */
export function matchupPlace(game: { venue_type: string; competition_kind?: string | null }): string {
  return kindWord(eventKind(game)) ?? game.venue_type;
}

/** H, A, and N stay Home, Away, and Neutral. A national kind is added after that word. */
export function commonPlace(game: { venue_type: "H" | "A" | "N"; competition_kind?: string | null }): string {
  const where = game.venue_type === "H" ? "Home" : game.venue_type === "A" ? "Away" : "Neutral";
  const word = kindWord(eventKind(game));
  return word ? `${where} · ${word}` : where;
}
