import type { TipCategory } from "./types.ts";

/** Icon counts, in order: hotel bed, restaurant fork, parking car, hangouts ticket, activities soccer ball. */
export const TIP_COUNT_ICONS = [
  { category: "HOTEL", label: "Hotels", icon: "bed" },
  { category: "RESTAURANT", label: "Restaurants", icon: "silverware-fork" },
  { category: "SIDELINE_TIP", label: "Parking", icon: "car" },
  { category: "COFFEE_GAP", label: "Hangouts", icon: "ticket" },
  { category: "ACTIVITY", label: "Activities", icon: "soccer" },
] as const satisfies readonly { category: TipCategory; label: string; icon: string }[];

export type TipCountIcon = (typeof TIP_COUNT_ICONS)[number]["icon"];

export type TipCount = { category: TipCategory; label: string; count: number; icon: TipCountIcon };

export function tipCounts(rows: { category: string }[]): TipCount[] {
  const counts = new Map<string, number>();
  for (const tip of rows) counts.set(tip.category, (counts.get(tip.category) ?? 0) + 1);
  return TIP_COUNT_ICONS.map((item) => ({ ...item, count: counts.get(item.category) ?? 0 }));
}
