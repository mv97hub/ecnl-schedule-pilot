import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { TIP_COUNT_ICONS, tipCounts } from "./tipCounts.ts";

test("tip counts use a bed, a fork, a car, a ticket, and a soccer ball", () => {
  assert.deepEqual(
    TIP_COUNT_ICONS.map((item) => [item.label, item.icon]),
    [
      ["Hotels", "bed"],
      ["Restaurants", "silverware-fork"],
      ["Parking", "car"],
      ["Hangouts", "ticket"],
      ["Activities", "soccer"],
    ],
  );
});

test("every category keeps a count, including zero", () => {
  assert.deepEqual(
    tipCounts([{ category: "HOTEL" }, { category: "HOTEL" }, { category: "ACTIVITY" }]).map((item) => [item.label, item.count]),
    [
      ["Hotels", 2],
      ["Restaurants", 0],
      ["Parking", 0],
      ["Hangouts", 0],
      ["Activities", 1],
    ],
  );
});

test("home tiles keep rating names whole and spread tip icons on one row", () => {
  const summary = readFileSync(new URL("../components/FieldFamilySummary.tsx", import.meta.url), "utf8");
  const counts = readFileSync(new URL("../components/TipCounts.tsx", import.meta.url), "utf8");
  const places = readFileSync(new URL("../app/(tabs)/places.tsx", import.meta.url), "utf8");
  const names = readFileSync(new URL("./fieldFamily.ts", import.meta.url), "utf8");
  assert.match(names, /SCORE_ROWS/);
  assert.match(summary, /flexWrap: "wrap"/);
  assert.match(summary, /flexShrink: 0/);
  assert.doesNotMatch(summary, /numberOfLines|ScrollView/);
  assert.match(summary, /<TipCounts[^>]*spread/);
  assert.doesNotMatch(summary, /No Family Tips Yet/);
  assert.doesNotMatch(summary, /cutlery|coffee/);
  assert.match(counts, /flexWrap: "nowrap"/);
  assert.match(counts, /justifyContent: spread \? "space-between"/);
  assert.match(counts, /accessibilityLabel=\{`\$\{item\.count\} \$\{item\.label\}`\}/);
  assert.doesNotMatch(counts, />\{item\.label\}</);
  assert.doesNotMatch(places, /Hotels \$\{|Food \$\{|cutlery|coffee/);
  assert.equal(places.split("<TipCounts").length - 1, 2);
});
