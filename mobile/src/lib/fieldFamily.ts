import { SCORE_ROWS } from "./placeCopy.ts";
import { tipCounts } from "./tipCounts.ts";

export type FamilyRating = { key: string; label: string; value: number | null };
export type FamilyTipCount = { category: string; label: string; count: number };

export type FamilyTile = { kind: "summary"; ratings: FamilyRating[]; tips: FamilyTipCount[] };

type FieldScores = {
  ratings_count: number;
  field_quality: number | null;
  referees: number | null;
  parent_vibe: number | null;
  parking_access: number | null;
  amenities: number | null;
  recommendations: { category: string }[];
};

/** Full score names, each kept whole. Every tip type keeps a count, including zero. */
export function familyTile(detail: FieldScores | null): FamilyTile {
  const ratings = SCORE_ROWS.map(([key, label]) => ({
    key,
    label,
    value: detail ? detail[key] : null,
  }));
  return {
    kind: "summary",
    ratings,
    tips: tipCounts(detail?.recommendations ?? []).map(({ category, label, count }) => ({ category, label, count })),
  };
}
