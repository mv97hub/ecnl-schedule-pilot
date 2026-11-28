import type { TipCategory } from "./types.ts";

export const FAMILY_TIP_EMPTY = "No Family Tips Yet";

const RATING_ROWS = [
  ["field_quality", "Field quality"],
  ["referees", "Referees"],
  ["parent_vibe", "Parent vibe"],
  ["parking_access", "Parking"],
  ["amenities", "Amenities"],
] as const;

const TIP_ROWS: { category: TipCategory; label: string }[] = [
  { category: "HOTEL", label: "Hotels" },
  { category: "RESTAURANT", label: "Restaurants" },
  { category: "SIDELINE_TIP", label: "Parking" },
  { category: "COFFEE_GAP", label: "Hangouts" },
  { category: "ACTIVITY", label: "Activities" },
];

export type FamilyRating = { key: string; label: string; value: number | null };
export type FamilyTipCount = { category: TipCategory; label: string; count: number };

export type FamilyTile =
  | { kind: "empty" }
  | { kind: "summary"; ratings: FamilyRating[]; tips: FamilyTipCount[] | null };

type FieldScores = {
  ratings_count: number;
  field_quality: number | null;
  referees: number | null;
  parent_vibe: number | null;
  parking_access: number | null;
  amenities: number | null;
  recommendations: { category: string }[];
};

/** Ratings in one row. Tip-type counts sit under that. No tips is the empty state. */
export function familyTile(detail: FieldScores | null): FamilyTile {
  if (!detail) return { kind: "empty" };
  const rows = detail.recommendations ?? [];
  if (detail.ratings_count <= 0 && rows.length === 0) return { kind: "empty" };
  const ratings = RATING_ROWS.map(([key, label]) => ({ key, label, value: detail[key] }));
  if (rows.length === 0) return { kind: "summary", ratings, tips: null };
  const counts = new Map<string, number>();
  for (const tip of rows) counts.set(tip.category, (counts.get(tip.category) ?? 0) + 1);
  return {
    kind: "summary",
    ratings,
    tips: TIP_ROWS.map((item) => ({ ...item, count: counts.get(item.category) ?? 0 })),
  };
}
