export type CompetitionKind = "conference" | "showcase" | "tournament" | "playoff";

const WORDS: Record<string, string> = {
  showcase: "Showcase",
  tournament: "Tournament",
  playoff: "Playoff",
};

export function eventKind(game: {
  competition_kind?: string | null;
  venue_type?: string | null;
}): CompetitionKind {
  const kind = (game.competition_kind || "").toLowerCase();
  if (kind === "showcase" || kind === "tournament" || kind === "playoff") return kind;
  if (kind === "conference") return game.venue_type === "Showcase" ? "showcase" : "conference";
  if (game.venue_type === "Showcase") return "showcase";
  return "conference";
}

export function kindWord(kind: string | null | undefined): string | null {
  if (!kind) return null;
  return WORDS[kind.toLowerCase()] ?? null;
}

export function KindBadge({ kind }: { kind: string | null | undefined }) {
  const word = kindWord(kind) ?? kindWord(eventKind({ competition_kind: kind }));
  if (!word) return null;
  return (
    <span
      data-kind={word.toLowerCase()}
      className="inline-flex shrink-0 items-center rounded-full border border-gold/70 bg-gold/15 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-navy"
    >
      {word}
    </span>
  );
}
