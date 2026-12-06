import type { LeagueGender, TierName } from "@/lib/leagues";

export type RememberedSquad = {
  id: number;
  tier: TierName;
  conference: string;
  ageGroup: string;
  gender: LeagueGender;
};

const KEY = "ecnl-selected-squad";

const SELECTION_KEYS = ["team", "gender", "conference", "age_group", "tier", "league"] as const;

export function selectionQuery(params: { get(name: string): string | null }): string {
  const next = new URLSearchParams();
  for (const key of SELECTION_KEYS) {
    const value = params.get(key);
    if (!value) continue;
    if (key === "league" && value !== "mls-next") continue;
    next.set(key, value);
  }
  const query = next.toString();
  return query ? `?${query}` : "";
}

export function shortConference(name: string): string {
  return name.replace(/^ECNL(?:\s+RL)?\s+(?:Boys|Girls)\s+/i, "").replace(/\s+20\d{2}-\d{2}$/i, "").trim();
}

export function rememberSquad(squad: RememberedSquad) {
  sessionStorage.setItem(KEY, JSON.stringify(squad));
}

export function rememberedSquad(): RememberedSquad | null {
  try {
    const raw = sessionStorage.getItem(KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<RememberedSquad>;
    if (typeof parsed.id !== "number" || !parsed.conference || !parsed.ageGroup) return null;
    if (parsed.tier !== "ECNL" && parsed.tier !== "ECNL-RL" && parsed.tier !== "MLS-NEXT" && parsed.tier !== "MLS-NEXT-2") return null;
    return {
      id: parsed.id,
      tier: parsed.tier,
      conference: parsed.conference,
      ageGroup: parsed.ageGroup,
      gender: parsed.gender === "girls" ? "girls" : "boys",
    };
  } catch {
    return null;
  }
}
