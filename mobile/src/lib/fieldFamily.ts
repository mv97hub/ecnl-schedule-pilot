import { tipCounts } from "./tipCounts.ts";

export const FAMILY_TIP_EMPTY = "No Family Tips Yet";

const RATING_ROWS = [
  ["field_quality", "Field quality"],
  ["referees", "Referees"],
  ["parent_vibe", "Parent vibe"],
  ["parking_access", "Parking"],
  ["amenities", "Amenities"],
] as const;

export type FamilyRating = { key: string; label: string; value: number | null };
export type FamilyTipCount = { category: string; label: string; count: number };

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

/** Ratings in one row. Icon counts sit under that. No tips is the empty state. */
export function familyTile(detail: FieldScores | null): FamilyTile {
  if (!detail) return { kind: "empty" };
  const rows = detail.recommendations ?? [];
  if (detail.ratings_count <= 0 && rows.length === 0) return { kind: "empty" };
  const ratings = RATING_ROWS.map(([key, label]) => ({ key, label, value: detail[key] }));
  if (rows.length === 0) return { kind: "summary", ratings, tips: null };
  return {
    kind: "summary",
    ratings,
    tips: tipCounts(rows).map(({ category, label, count }) => ({ category, label, count })),
  };
}
