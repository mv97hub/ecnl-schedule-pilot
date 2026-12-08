import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { complexName, groupPlaceFields, nextGameForGroup, type PlaceField } from "./placeFields.ts";

function field(venueName: string, city = "Bradenton", state = "FL", venueKey?: string): PlaceField {
  return {
    venue_key: venueKey ?? `${venueName}|${city}|${state}`.toLowerCase(),
    venue_name: venueName,
    city,
    state,
  };
}

test("split_venue names stay one complex and a trailing MLS number joins them", () => {
  assert.equal(complexName("Davis Park - Field 1"), "Davis Park");
  assert.equal(complexName("Davis Park - Field 2"), "Davis Park");
  assert.equal(complexName("Central Park #3"), "Central Park");
  assert.equal(complexName("Matt Park – Field 2"), "Matt Park");
  assert.equal(complexName("Veterans Park"), "Veterans Park");
  assert.equal(complexName("Crocker Amazon Soccer Field 3"), "Crocker Amazon Soccer");
  assert.equal(complexName("IMG Academy Field"), "IMG Academy Field");
  assert.equal(complexName("IMG Academy Field - 1"), "IMG Academy Field");
  assert.equal(complexName("IMG Academy Field - 11"), "IMG Academy Field");
  assert.equal(complexName("IMG Academy Field – 11"), "IMG Academy Field");
  assert.equal(complexName("IMG Academy Fields - 4"), "IMG Academy Fields");
  assert.equal(complexName("Station - 12"), "Station - 12");
  assert.equal(complexName("Legends FC - Del Mar"), "Legends FC - Del Mar");
});

test("MLS numbered rows collapse to one complex and the same address", () => {
  const grouped = groupPlaceFields([
    field("IMG Academy Field - 11"),
    field("IMG Academy Field"),
    field("IMG Academy Field - 1"),
    field("IMG Academy Field - 2", "Bradenton", "GA"),
    field("Other Complex"),
  ]);
  assert.deepEqual(
    grouped.map((group) => [group.label, group.field.venue_name, group.members.length]),
    [
      ["IMG Academy Field", "IMG Academy Field", 3],
      ["IMG Academy Field", "IMG Academy Field - 2", 1],
      ["Other Complex", "Other Complex", 1],
    ],
  );
  assert.equal(grouped[0]?.field.venue_key, "img academy field|bradenton|fl");
  assert.deepEqual(
    grouped[0]?.members.map((member) => member.venue_name),
    ["IMG Academy Field - 11", "IMG Academy Field", "IMG Academy Field - 1"],
  );
});

test("an already grouped ECNL list keeps its names, keys, and order", () => {
  const rows = [field("Annex Grounds", "Probeville", "FL", "annex|probeville|FL"), field("Davis Park", "Probeville", "FL", "davis|probeville|FL")];
  const grouped = groupPlaceFields(rows);
  assert.deepEqual(
    grouped.map((group) => [group.label, group.field.venue_key, group.members.length]),
    [
      ["Annex Grounds", "annex|probeville|FL", 1],
      ["Davis Park", "davis|probeville|FL", 1],
    ],
  );
});

test("Davis Park field numbers still share one row and one address", () => {
  const grouped = groupPlaceFields([
    field("Davis Park - Field 2", "Probeville", "FL", "field-2"),
    field("Davis Park - Field 1", "Probeville", "FL", "field-1"),
    field("Davis Park - Field 1", "Other", "FL", "elsewhere"),
  ]);
  assert.deepEqual(
    grouped.map((group) => [group.label, group.members.length, group.field.venue_key]),
    [
      ["Davis Park", 1, "elsewhere"],
      ["Davis Park", 2, "field-2"],
    ],
  );
});

test("the grouped row keeps the opened field's next game", () => {
  const group = groupPlaceFields([
    field("IMG Academy Field - 11", "Bradenton", "FL", "numbered"),
    field("IMG Academy Field", "Bradenton", "FL", "bare"),
  ])[0];
  assert.ok(group);
  const games = {
    numbered: { id: 2, starts_at: "2026-12-01T15:00:00Z" },
    bare: { id: 9, starts_at: "2026-12-08T15:00:00Z" },
  };
  assert.equal(nextGameForGroup(group, (key) => games[key as keyof typeof games])?.id, 9);
  assert.equal(nextGameForGroup(group, (key) => (key === "numbered" ? games.numbered : undefined))?.id, 2);
  assert.equal(nextGameForGroup(group, () => undefined), undefined);
});

test("only the Fields tab groups places, and the row still opens a field", () => {
  const places = readFileSync(new URL("../app/(tabs)/places.tsx", import.meta.url), "utf8");
  const fieldsBlock = between(places, 'section === "fields"', 'section === "tips"');
  assert.match(places, /groupPlaceFields\(fields\)/);
  assert.match(fieldsBlock, /groupedFields\.map/);
  assert.match(fieldsBlock, /nextGameForGroup/);
  assert.match(fieldsBlock, /openField\(group\.field\)/);
  assert.match(fieldsBlock, /Next game/);
  assert.doesNotMatch(fieldsBlock, /locations\.data\.fields\.map/);
  assert.doesNotMatch(between(places, 'section === "maps"', 'section === "fields"'), /groupPlaceFields/);
  assert.match(between(places, 'section === "tips"', 'section === "ratings"'), /locations\.data\.fields\.map/);
  const appJson = readFileSync(new URL("../../app.json", import.meta.url), "utf8");
  assert.match(appJson, /"version": "1\.1\.5"/);
});

function between(source: string, start: string, end: string): string {
  const from = source.indexOf(start);
  const to = source.indexOf(end, from + start.length);
  assert.ok(from >= 0 && to > from, `${start} before ${end}`);
  return source.slice(from, to);
}
