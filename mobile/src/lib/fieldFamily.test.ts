import assert from "node:assert/strict";
import { test } from "node:test";

import { FAMILY_TIP_EMPTY, familyTile } from "./fieldFamily.ts";

const scores = {
  ratings_count: 2,
  field_quality: 4.5,
  referees: 3,
  parent_vibe: null,
  parking_access: 4,
  amenities: 2,
  recommendations: [{ category: "HOTEL" }, { category: "HOTEL" }, { category: "SIDELINE_TIP" }],
};

test("a field with no ratings and no tips is the empty state", () => {
  assert.equal(FAMILY_TIP_EMPTY, "No Family Tips Yet");
  assert.deepEqual(
    familyTile({ ...scores, ratings_count: 0, recommendations: [] }),
    { kind: "empty" },
  );
  assert.equal(familyTile(null).kind, "empty");
});

test("ratings stay on one row and tip types keep a count", () => {
  const tile = familyTile(scores);
  assert.equal(tile.kind, "summary");
  if (tile.kind !== "summary" || tile.tips == null) return;
  assert.deepEqual(
    tile.ratings.map((item) => item.label),
    ["Field quality", "Referees", "Parent vibe", "Parking", "Amenities"],
  );
  assert.equal(tile.ratings.find((item) => item.key === "parent_vibe")?.value, null);
  assert.deepEqual(
    tile.tips.map((item) => [item.label, item.count]),
    [
      ["Hotels", 2],
      ["Restaurants", 0],
      ["Parking", 1],
      ["Hangouts", 0],
      ["Activities", 0],
    ],
  );
});

test("ratings without tips keep the rating row and leave the tip counts empty", () => {
  const tile = familyTile({ ...scores, recommendations: [] });
  assert.equal(tile.kind, "summary");
  if (tile.kind !== "summary") return;
  assert.equal(tile.ratings.length, 5);
  assert.equal(tile.tips, null);
});
