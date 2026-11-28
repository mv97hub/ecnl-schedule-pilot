import type { TipCategory } from "@/lib/types";

export const SCORE_ROWS = [
  ["field_quality", "Field quality"],
  ["referees", "Referees"],
  ["parent_vibe", "Parent and sideline vibe"],
  ["parking_access", "Parking and walkability"],
  ["amenities", "Amenities"],
] as const;

export type ScoreKey = (typeof SCORE_ROWS)[number][0];

/** Hotel and restaurant notes are optional once the place name is present. */
export function tipNoteOptional(category: TipCategory): boolean {
  return category === "HOTEL" || category === "RESTAURANT";
}

export const TIP_CATEGORIES: { id: TipCategory; label: string }[] = [
  { id: "HOTEL", label: "Hotel" },
  { id: "RESTAURANT", label: "Team Food and Dining" },
  { id: "COFFEE_GAP", label: "Between-Game Hangout" },
  { id: "ACTIVITY", label: "Activity" },
  { id: "SIDELINE_TIP", label: "Sideline and Parking Tip" },
];

export const TIP_TABS: { id: string; label: string; categories: TipCategory[] | null }[] = [
  { id: "all", label: "All Tips", categories: null },
  { id: "hotels", label: "Hotels", categories: ["HOTEL"] },
  { id: "food", label: "Team Food and Dining", categories: ["RESTAURANT"] },
  { id: "hangouts", label: "Between-Game Hangouts", categories: ["COFFEE_GAP", "ACTIVITY"] },
  { id: "sideline", label: "Sideline and Parking Tips", categories: ["SIDELINE_TIP"] },
];

export const TIP_TAGS = [
  "Good for Big Teams",
  "Quick Carbs",
  "Close to Fields",
  "Free Breakfast",
  "Paid Parking",
  "Bring Shade",
  "Good for Team Dinner",
  "Within 10 minutes of Fields",
  "Great Wi-Fi",
] as const;

export function categoryLabel(category: string): string {
  return TIP_CATEGORIES.find((item) => item.id === category)?.label ?? category;
}

export function scoreText(value: number | null): string {
  return value == null ? "—" : value.toFixed(1);
}

export function countLabel(count: number, singular: string, plural: string): string {
  return `${count} ${count === 1 ? singular : plural}`;
}

export function tipScore(tip: { upvotes: number; downvotes: number }): number {
  return tip.upvotes - tip.downvotes;
}

/** Highest net score first. A newer tip wins a tie, then the higher id. */
export function sortTips<T extends { upvotes: number; downvotes: number; created_at: string; id: number }>(tips: T[]): T[] {
  return [...tips].sort((a, b) => tipScore(b) - tipScore(a) || b.created_at.localeCompare(a.created_at) || b.id - a.id);
}
