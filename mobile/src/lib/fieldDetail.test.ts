import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { FIELD_LOAD_LIMIT_MS, fieldLoadPhase, normalizeFieldDetail, withDeadline } from "./fieldDetail.ts";
import { sortTips } from "./placeCopy.ts";
import { tipCounts } from "./tipCounts.ts";

const FULL = {
  venue_key: "bayshore sports complex|north fort myers|FL",
  venue_name: "Bayshore Sports Complex",
  city: "North Fort Myers",
  state: "FL",
  field_quality: 4,
  referees: 3,
  parent_vibe: null,
  parking_access: 5,
  amenities: 4,
  overall: 4,
  ratings_count: 2,
  recommendations_count: 1,
  upcoming_games: 1,
  total_games: 2,
  recommendations: [
    {
      id: 9,
      venue_key: "bayshore sports complex|north fort myers|FL",
      category: "RESTAURANT",
      title: "Cafe",
      rating: 5,
      review_text: "Quick",
      tags: ["Close to Fields"],
      author_name: "Alex",
      upvotes: 2,
      downvotes: 0,
      my_vote: null,
      created_at: "2026-11-01T00:00:00Z",
      map_url: "https://maps.example/cafe",
    },
  ],
  upcoming: [
    {
      id: 1,
      starts_at: "2027-01-10T19:00:00Z",
      home_team: "AC Florida West",
      away_team: "Athletic Club Florida",
      status: "SCHEDULED",
      home_score: null,
      away_score: null,
      field_name: "Field 3",
    },
  ],
  recent: [],
};

test("loading clears for a full field and stays cleared while a refetch is in flight", () => {
  const place = normalizeFieldDetail(FULL);
  assert.equal(place?.venue_name, "Bayshore Sports Complex");
  assert.equal(place?.recommendations.length, 1);
  assert.equal(place?.recommendations[0]?.tags.join(" · "), "Close to Fields");
  assert.equal(place?.upcoming[0]?.home_team, "AC Florida West");
  assert.equal(sortTips(place?.recommendations ?? []).length, 1);
  assert.equal(tipCounts(place?.recommendations ?? []).length, 5);
  assert.equal(fieldLoadPhase({ canRequest: true, fetching: false, paused: false, place }), "ready");
  assert.equal(fieldLoadPhase({ canRequest: true, fetching: true, paused: false, place }), "ready");
});

test("a thin or partial field still leaves the spinner", () => {
  const thin = normalizeFieldDetail(
    { venue_name: "Bayshore Sports Complex", city: "North Fort Myers", state: "FL", recommendations: null, upcoming: null, recent: null },
    { venueKey: "bayshore sports complex|north fort myers|FL" },
  );
  assert.ok(thin);
  assert.equal(thin.venue_key, "bayshore sports complex|north fort myers|FL");
  assert.equal(thin.venue_name, "Bayshore Sports Complex");
  assert.deepEqual(thin.recommendations, []);
  assert.deepEqual(thin.upcoming, []);
  assert.deepEqual(thin.recent, []);
  assert.equal(thin.my_rating, null);
  assert.equal(thin.overall, null);
  assert.doesNotThrow(() => sortTips(thin.recommendations));
  assert.doesNotThrow(() => tipCounts(thin.recommendations));
  assert.equal(fieldLoadPhase({ canRequest: true, fetching: false, paused: false, place: thin }), "ready");

  const holey = normalizeFieldDetail({
    venue_name: "JetBlue Park",
    recommendations: [{ id: 4, title: "Lot" }],
  });
  assert.equal(holey?.recommendations[0]?.review_text, "");
  assert.deepEqual(holey?.recommendations[0]?.tags, []);
  assert.equal(holey?.recommendations[0]?.created_at, "");
  assert.doesNotThrow(() => holey?.recommendations[0]?.review_text.trim());
  assert.doesNotThrow(() => holey?.recommendations[0]?.tags.join(" · "));
  assert.doesNotThrow(() => sortTips(holey?.recommendations ?? []));
  assert.equal(fieldLoadPhase({ canRequest: true, fetching: true, paused: false, place: holey }), "ready");
});

test("a missing payload or a paused request is an error, not another spin", () => {
  assert.equal(normalizeFieldDetail(null), null);
  assert.equal(normalizeFieldDetail(undefined), null);
  assert.equal(fieldLoadPhase({ canRequest: true, fetching: false, paused: false, place: null }), "error");
  assert.equal(fieldLoadPhase({ canRequest: true, fetching: false, paused: true, place: null }), "error");
  assert.equal(fieldLoadPhase({ canRequest: true, fetching: true, paused: true, place: null }), "error");
  assert.equal(fieldLoadPhase({ canRequest: false, fetching: true, paused: false, place: null }), "missing");
});

test("the spinner is only for a request that is still in flight", () => {
  assert.equal(fieldLoadPhase({ canRequest: true, fetching: true, paused: false, place: null }), "loading");
});

test("a detail request that never settles stops loading", async () => {
  assert.equal(FIELD_LOAD_LIMIT_MS, 12_000);
  await assert.rejects(withDeadline(new Promise(() => undefined), 15), /Request failed/);
  assert.equal(fieldLoadPhase({ canRequest: true, fetching: false, paused: false, place: null }), "error");
});

test("the field screen asks the load phase instead of spinning on isPending", () => {
  const source = readFileSync(new URL("../components/PlaceDetail.tsx", import.meta.url), "utf8");
  assert.match(source, /fieldLoadPhase\(/);
  assert.match(source, /normalizeFieldDetail\(/);
  assert.match(source, /withDeadline\(/);
  assert.match(source, /Loading this field/);
  assert.doesNotMatch(source, /if \(detail\.isPending\)/);
});

test("a detail response that arrives in time is kept", async () => {
  const place = normalizeFieldDetail(await withDeadline(Promise.resolve(FULL), FIELD_LOAD_LIMIT_MS));
  assert.equal(place?.venue_name, "Bayshore Sports Complex");
  assert.equal(fieldLoadPhase({ canRequest: true, fetching: false, paused: false, place }), "ready");
});
