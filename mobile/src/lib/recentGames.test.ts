import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { lastPlayedChips, type RecentGameSource } from "./recentGames.ts";

function game(overrides: Partial<RecentGameSource> & Pick<RecentGameSource, "id" | "startsAt">): RecentGameSource {
  return {
    status: "COMPLETED",
    side: "home",
    homeScore: 2,
    awayScore: 1,
    result: "W",
    venueName: "Pinecrest Sports Complex",
    city: "Fort Myers",
    state: "FL",
    fieldName: "Field 2",
    opponentName: "Weston FC -",
    squadLabel: "U15 Boys",
    ...overrides,
  };
}

test("a played game older than ten days stays when it is one of the last three", () => {
  const chips = lastPlayedChips([
    game({ id: 1, startsAt: "2026-10-01T15:00:00Z", result: "W", homeScore: 2, awayScore: 0, squadLabel: "U13 Girls", opponentName: "Old Club", venueName: "Old Park", fieldName: null }),
    game({ id: 2, startsAt: "2026-11-21T18:00:00Z", result: "W", homeScore: 2, awayScore: 1 }),
    game({ id: 3, startsAt: "2026-11-27T23:00:00Z", result: "L", side: "away", homeScore: 3, awayScore: 1, squadLabel: "U16 Boys", opponentName: "Coral Springs United", venueName: "Heron Bay Athletic Fields", fieldName: "Field 3" }),
    game({ id: 5, startsAt: "2026-11-28T15:00:00Z", status: "SCHEDULED", result: null, homeScore: null, awayScore: null }),
  ]);
  assert.deepEqual(chips.map((chip) => chip.id), [3, 2, 1]);
  assert.equal(chips[0]?.score, "1\u20133");
  assert.equal(chips[0]?.result, "L");
  assert.equal(chips[0]?.matchup, "U16 Boys at Coral Springs United");
  assert.equal(chips[0]?.fieldLine, "Heron Bay Athletic Fields · Field 3");
  assert.equal(chips[1]?.matchup, "U15 Boys vs Weston FC");
  assert.equal(chips[1]?.score, "2\u20131");
  assert.equal(chips[2]?.fieldLine, "Old Park");
});

test("only the three newest played games are kept, including one inside the old ten-day window", () => {
  const chips = lastPlayedChips([
    game({ id: 1, startsAt: "2026-11-18T15:00:00Z" }),
    game({ id: 2, startsAt: "2026-11-21T15:00:00Z" }),
    game({ id: 3, startsAt: "2026-11-22T15:00:00Z", result: "D", homeScore: 0, awayScore: 0, side: "away" }),
    game({ id: 4, startsAt: "2026-11-27T15:00:00Z", result: "L", side: "away", homeScore: 3, awayScore: 1 }),
    game({ id: 4, startsAt: "2026-11-27T15:00:00Z", result: "L", side: "away", homeScore: 3, awayScore: 1, squadLabel: "U13 Girls" }),
  ]);
  assert.deepEqual(chips.map((chip) => chip.id), [4, 3, 2]);
  assert.equal(chips[1]?.score, "0\u20130");
  assert.equal(chips[1]?.result, "D");
});

test("the home header stacks those chips and drops the club record", () => {
  const home = readFileSync(new URL("../components/SignedInHome.tsx", import.meta.url), "utf8");
  const index = readFileSync(new URL("../app/(tabs)/index.tsx", import.meta.url), "utf8");
  assert.match(home, /Recent games/);
  assert.doesNotMatch(home, /RECENT GAMES/);
  assert.match(home, /lastPlayedChips/);
  assert.match(home, /if \(!enabledTeams\.includes\(team\.id\)\) return \[\];/);
  assert.match(home, /visibleGames/);
  const filters = home.indexOf("teamFilterLabel");
  const slider = home.indexOf("<WindowSlider");
  const recent = home.indexOf(">Recent games<");
  const map = home.indexOf("<FieldMap");
  const locations = home.indexOf(">Upcoming locations<");
  assert.ok(filters > 0 && filters < slider && slider < recent && recent < map && map < locations);
  assert.doesNotMatch(home, /Upcoming opponents/);
  assert.match(home, /<GameLinks/);
  assert.match(home, /<Crest/);
  assert.match(home, /NavyHeader/);
  assert.match(home, /visibleHomeClub/);
  assert.match(home, /logoUri=\{headerLogo\}/);
  assert.doesNotMatch(home, /assets\/icon\.png/);
  assert.doesNotMatch(home, /Premier Gameday HQ/);
  assert.doesNotMatch(home, /color: colors\.gold/);
  assert.match(home, /toggleTeamSelection/);
  assert.doesNotMatch(home, /Teams ·/);
  assert.doesNotMatch(home, /label="All"/);
  assert.doesNotMatch(home, /label="Clear"/);
  assert.match(home, /borderLeftColor: colors\.gold/);
  assert.doesNotMatch(home, /FieldFamilySummary/);
  assert.doesNotMatch(home, /textDecorationLine: "underline"\}\>Edit club and teams/);
  assert.match(home, /placePath\(/);
  assert.doesNotMatch(home, />Add a tip</);
  assert.doesNotMatch(home, /tip:\s*true/);
  assert.doesNotMatch(home, /W-D-L|Last 10 days|LAST 10/);
  assert.match(index, /Last 10 days \$\{last\.wins\}-\$\{last\.draws\}-\$\{last\.losses\}/);
  assert.doesNotMatch(index, /Last 10 days[^`]*W-D-L/);
});
