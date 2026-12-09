import assert from "node:assert/strict";
import { test } from "node:test";

import { previousDirectMatch, previousMatchLabel } from "./directMatch.ts";
import type { DirectMatch } from "./types.ts";

const teamA = 11;
const teamB = 22;

function meeting(overrides: Partial<DirectMatch> = {}): DirectMatch {
  return {
    game_id: 1,
    date: "2026-01-15",
    kickoff_time: "12:00",
    complex_name: "Automation Field",
    field_number: null,
    city: "Fort Lauderdale",
    state: "FL",
    status: "COMPLETED",
    home_team_id: teamA,
    away_team_id: teamB,
    home_score: 2,
    away_score: 1,
    venue_type: "H",
    team_a_result: "W",
    team_b_result: "L",
    winner: "team_a",
    ...overrides,
  };
}

test("the previous meeting is the newest completed game with a real score", () => {
  const older = meeting({ game_id: 1, date: "2025-11-02", home_score: 0, away_score: 0 });
  const newer = meeting({ game_id: 2, date: "2026-03-08", kickoff_time: "09:00", home_score: 1, away_score: 3 });
  const laterSameDay = meeting({ game_id: 3, date: "2026-03-08", kickoff_time: "18:30", home_score: 4, away_score: 2 });
  const scheduled = meeting({ game_id: 4, date: "2027-01-30", status: "SCHEDULED", home_score: null, away_score: null, team_a_result: null, team_b_result: null, winner: null });
  const missing = meeting({ game_id: 5, date: "2026-06-01", home_score: null, away_score: null, team_a_result: null, team_b_result: null, winner: null });
  const found = previousDirectMatch([older, scheduled, missing, newer, laterSameDay], teamA);
  assert.equal(found?.game_id, 3);
  assert.equal(previousMatchLabel(found!, teamA), "Last match · Mar 8, 2026 · 4–2");
});

test("an away score for team A stays on the left and a missing score is not invented", () => {
  const away = meeting({ home_team_id: teamB, away_team_id: teamA, home_score: 1, away_score: 4, team_a_result: "W", team_b_result: "L", winner: "team_a" });
  assert.equal(previousMatchLabel(away, teamA), "Last match · Jan 15, 2026 · 4–1");
  const blank = meeting({ home_score: null, away_score: null, team_a_result: null, team_b_result: null, winner: null });
  assert.equal(previousMatchLabel(blank, teamA), null);
  assert.equal(previousDirectMatch([blank, meeting({ status: "POSTPONED", home_score: null, away_score: null })], teamA), null);
  assert.equal(previousDirectMatch([], teamA), null);
});
