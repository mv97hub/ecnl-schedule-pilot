import assert from "node:assert/strict";
import { test } from "node:test";

import { familyTile } from "./fieldFamily.ts";

const scores = {
  ratings_count: 2,
  field_quality: 4.5,
  referees: 3,
  parent_vibe: null,
  parking_access: 4,
  amenities: 2,
  recommendations: [{ category: "HOTEL" }, { category: "HOTEL" }, { category: "SIDELINE_TIP" }],
};

const zeroTips = [
  ["Hotels", 0],
  ["Restaurants", 0],
  ["Parking", 0],
  ["Hangouts", 0],
  ["Activities", 0],
];

test("a field with no ratings and no tips still shows the rating row and zero counts", () => {
  const tile = familyTile({ ...scores, ratings_count: 0, recommendations: [] });
  assert.equal(tile.kind, "summary");
  assert.equal(tile.ratings.length, 5);
  assert.deepEqual(
    tile.tips.map((item) => [item.label, item.count]),
    zeroTips,
  );
  const missing = familyTile(null);
  assert.equal(missing.kind, "summary");
  assert.deepEqual(
    missing.ratings.map((item) => item.value),
    [null, null, null, null, null],
  );
  assert.deepEqual(
    missing.tips.map((item) => [item.label, item.count]),
    zeroTips,
  );
});

test("ratings use the full score names and tip types keep a count", () => {
  const tile = familyTile(scores);
  assert.equal(tile.kind, "summary");
  assert.deepEqual(
    tile.ratings.map((item) => item.label),
    ["Field quality", "Referees", "Parent and sideline vibe", "Parking and walkability", "Amenities"],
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

test("ratings without tips keep the rating row and show zero for each tip type", () => {
  const tile = familyTile({ ...scores, recommendations: [] });
  assert.equal(tile.kind, "summary");
  assert.equal(tile.ratings.length, 5);
  assert.deepEqual(
    tile.tips.map((item) => [item.label, item.count]),
    zeroTips,
  );
});
