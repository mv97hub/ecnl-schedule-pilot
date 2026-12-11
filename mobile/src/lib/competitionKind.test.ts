import assert from "node:assert/strict";
import { test } from "node:test";

import { commonPlace, eventKind, kindWord, matchupPlace, schedulePlace } from "./competitionKind.ts";

test("a missing competition kind is a conference game", () => {
  assert.equal(eventKind({}), "conference");
  assert.equal(eventKind({ competition_kind: null }), "conference");
  assert.equal(eventKind({ competition_kind: "" }), "conference");
  assert.equal(eventKind({ competition_kind: "friendly" }), "conference");
  assert.equal(kindWord(undefined), null);
  assert.equal(kindWord("conference"), null);
  assert.equal(schedulePlace({ side: "home" }), "Home");
  assert.equal(schedulePlace({ side: "away", competition_kind: "conference" }), "Away");
  assert.equal(matchupPlace({ venue_type: "Showcase" }), "Showcase");
  assert.equal(matchupPlace({ venue_type: "Home", competition_kind: "conference" }), "Home");
  assert.equal(commonPlace({ venue_type: "N" }), "Neutral");
  assert.equal(commonPlace({ venue_type: "H", competition_kind: "conference" }), "Home");
  assert.equal(commonPlace({ venue_type: "A" }), "Away");
});

test("showcase, tournament, and playoff come from competition_kind", () => {
  assert.equal(eventKind({ competition_kind: "SHOWCASE" }), "showcase");
  assert.equal(schedulePlace({ side: "away", competition_kind: "showcase" }), "Showcase");
  assert.equal(schedulePlace({ side: "home", competition_kind: "tournament" }), "Tournament");
  assert.equal(schedulePlace({ side: "away", competition_kind: "playoff" }), "Playoff");
  assert.equal(matchupPlace({ venue_type: "Showcase", competition_kind: "tournament" }), "Tournament");
  assert.equal(matchupPlace({ venue_type: "Showcase", competition_kind: "playoff" }), "Playoff");
  assert.equal(matchupPlace({ venue_type: "Away", competition_kind: "showcase" }), "Showcase");
  assert.equal(commonPlace({ venue_type: "N", competition_kind: "tournament" }), "Neutral · Tournament");
  assert.equal(commonPlace({ venue_type: "H", competition_kind: "playoff" }), "Home · Playoff");
  assert.equal(kindWord("showcase"), "Showcase");
});
