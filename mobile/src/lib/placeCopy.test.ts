import assert from "node:assert/strict";
import { test } from "node:test";

import { SCORE_ROWS, sortTips, tipScore } from "./placeCopy.ts";

test("amenities stays the full word", () => {
  const amenities = SCORE_ROWS.find(([key]) => key === "amenities");
  assert.equal(amenities?.[1], "Amenities");
});

test("visible score names use the same stored keys", () => {
  assert.deepEqual(
    SCORE_ROWS.map(([key, label]) => [key, label]),
    [
      ["field_quality", "Field quality"],
      ["referees", "Referees"],
      ["parent_vibe", "Sideline vibe"],
      ["parking_access", "Parking"],
      ["amenities", "Amenities"],
    ],
  );
  const labels = SCORE_ROWS.map(([, label]) => label).join("\n");
  assert.doesNotMatch(labels, /Parent and sideline vibe/);
  assert.doesNotMatch(labels, /Parking and walkability/i);
});

test("tips sort by highest net score", () => {
  const rows = sortTips([
    { id: 1, upvotes: 1, downvotes: 4, created_at: "2026-11-01T00:00:00Z" },
    { id: 2, upvotes: 5, downvotes: 1, created_at: "2026-11-01T00:00:00Z" },
    { id: 3, upvotes: 5, downvotes: 1, created_at: "2026-11-02T00:00:00Z" },
    { id: 4, upvotes: 2, downvotes: 2, created_at: "2026-11-03T00:00:00Z" },
  ]);
  assert.deepEqual(rows.map((tip) => tip.id), [3, 2, 4, 1]);
  assert.equal(tipScore(rows[0]), 4);
  assert.equal(tipScore(rows[3]), -3);
});
