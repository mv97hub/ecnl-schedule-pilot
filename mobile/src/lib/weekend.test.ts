import assert from "node:assert/strict";
import { register } from "node:module";
import { test } from "node:test";

import type { WeekendGame } from "./types.ts";

// The app import is extensionless so tsc accepts it. Node tests still need the .ts file.
register("data:text/javascript," + encodeURIComponent(`
export async function resolve(specifier, context, nextResolve) {
  if ((specifier.startsWith("./") || specifier.startsWith("../")) && !/\\.[cm]?[jt]s$/.test(specifier)) {
    return nextResolve(specifier + ".ts", context);
  }
  return nextResolve(specifier, context);
}
`));

const { buildPins, buildStops, clubShortName, pinNumbers, sharedClubLogo, tablePlace, teamChip, teamFilterLabel, teamSheetLabel, toggleTeamSelection, visibleGames } = await import("./weekend.ts");

const note = { surface: null, parking: null, line: null };

function game(overrides: Partial<WeekendGame> & Pick<WeekendGame, "id" | "day" | "squad">): WeekendGame {
  return {
    starts_at: "2026-11-28T18:00:00Z",
    timezone: "America/New_York",
    status: "SCHEDULED",
    side: "away",
    complex_name: "Complex",
    field_name: "Field 1",
    city: "Jacksonville",
    state: "FL",
    venue_key: "complex",
    opponent_id: 9,
    opponent_name: "Squad",
    opponent_logo_url: null,
    opponent_club_name: "Rivals",
    pin: { latitude: 30.2, longitude: -81.6 },
    pin_missing: false,
    note,
    ...overrides,
  };
}

const boys = { id: 1, name: "Surf", age_group: "U14", gender: "boys" as const, tier: "ECNL" };
const girls = { id: 2, name: "Surf", age_group: "U14", gender: "girls" as const, tier: "ECNL" };

test("a postponed game stays in the list and is not marked missing", () => {
  const stops = buildStops([
    game({ id: 1, day: "2026-11-28", squad: boys, status: "POSTPONED", pin: null, pin_missing: false }),
  ]);
  assert.equal(stops.length, 1);
  assert.equal(stops[0]?.pin, null);
  assert.equal(stops[0]?.pinMissing, false);
  assert.equal(buildPins(stops).length, 0);
});

test("a missing stored point is labeled and a stored point is numbered once", () => {
  const stops = buildStops([
    game({ id: 1, day: "2026-11-28", squad: boys, pin: null, pin_missing: true, venue_key: "open" }),
    game({ id: 2, day: "2026-11-28", squad: girls, pin: { latitude: 30.2, longitude: -81.6 }, venue_key: "same" }),
    game({ id: 3, day: "2026-11-29", squad: boys, pin: { latitude: 30.200001, longitude: -81.600001 }, venue_key: "same" }),
  ]);
  assert.equal(stops[0]?.pinMissing, true);
  const pins = buildPins(stops);
  assert.equal(pins.length, 1);
  assert.equal(pins[0]?.number, 1);
  const numbers = pinNumbers(stops, pins);
  assert.equal(numbers.get(stops[1]!.id), 1);
  assert.equal(numbers.get(stops[2]!.id), 1);
});

test("the window and team switches filter the games already returned", () => {
  const games = [
    game({ id: 1, day: "2026-11-27", squad: boys }),
    game({ id: 2, day: "2026-12-20", squad: girls }),
    game({ id: 3, day: "2026-11-28", squad: girls }),
  ];
  const shown = visibleGames(games, "2026-11-27", "2026-12-01", [1]);
  assert.deepEqual(shown.map((item) => item.id), [1]);
});

test("games without a venue key stay in separate rows", () => {
  const stops = buildStops([
    game({ id: 1, day: "2026-11-28", squad: boys, venue_key: "", complex_name: "One", city: "Atlantic Beach", state: "FL" }),
    game({ id: 2, day: "2026-11-28", squad: girls, venue_key: "", complex_name: "Two", city: "Savannah", state: "GA" }),
  ]);
  assert.equal(stops.length, 2);
});

test("home team pills name the age and side, and keep the club only when those match", () => {
  const younger = { id: 1, name: "Sporting SA JAX", age_group: "U13", gender: "boys" as const, tier: "ECNL" };
  const older = { id: 2, name: "Sporting SA JAX", age_group: "U16", gender: "boys" as const, tier: "ECNL" };
  assert.equal(teamChip(younger, [younger, older]), "U13 Boys");
  assert.equal(teamChip(older, [younger, older]), "U16 Boys");
  const girls = { id: 3, name: "Sporting SA JAX", age_group: "U13", gender: "girls" as const, tier: "ECNL" };
  assert.equal(teamChip(girls, [younger, girls]), "U13 Girls");
  const other = { id: 4, name: "Florida Premier", age_group: "U13", gender: "boys" as const, tier: "ECNL" };
  assert.equal(teamChip(younger, [younger, other]), "U13 Boys · Sporting SA JAX");
  assert.equal(teamChip(other, [younger, other]), "U13 Boys · Florida Premier");
  const regional = { id: 5, name: "Florida Kraze Krush", age_group: "U13", gender: "boys" as const, tier: "ECNL-RL" };
  assert.equal(teamChip(regional, [younger, regional]), "U13 Boys RL");
  assert.equal(teamChip(younger, [younger, regional]), "U13 Boys");
  assert.equal(teamChip({ ...regional, tier: "ECNL RL", gender: "girls", age_group: "U16" }, []), "U16 Girls RL");
  const otherRegional = { id: 6, name: "Florida Premier", age_group: "U13", gender: "boys" as const, tier: "ECNL-RL" };
  assert.equal(teamChip(regional, [regional, otherRegional]), "U13 Boys RL · Florida Kraze Krush");
  assert.equal(teamChip(otherRegional, [regional, otherRegional]), "U13 Boys RL · Florida Premier");
});

test("a home filter is sex, age, full name, then RL or AC, and keeps the last team on", () => {
  const jacksonville = { id: 7, name: "Jacksonville FC", age_group: "U16", gender: "boys" as const, tier: "ECNL-RL" };
  const sporting = { id: 2, name: "Sporting SA JAX", age_group: "U16", gender: "boys" as const, tier: "ECNL" };
  assert.equal(teamFilterLabel(jacksonville), "B U16 Jacksonville FC RL");
  assert.equal(teamFilterLabel(sporting), "B U16 Sporting SA JAX");
  assert.equal(teamFilterLabel({ ...sporting, gender: "girls", age_group: "U13" }), "G U13 Sporting SA JAX");
  assert.equal(teamFilterLabel({ ...sporting, name: "Jacksonville", age_group: "U13", tier: "MLS-NEXT-2" }), "B U13 Jacksonville AC");
  assert.equal(teamFilterLabel({ ...sporting, tier: "MLS-NEXT" }), "B U16 Sporting SA JAX");
  assert.deepEqual(toggleTeamSelection([7, 2], 2), [7]);
  assert.deepEqual(toggleTeamSelection([7], 7), [7]);
  assert.deepEqual(toggleTeamSelection([7], 2), [7, 2]);
});

test("a team sheet names the age, side, RL, and club short name", () => {
  const jacksonville = { id: 7, name: "Jacksonville FC", age_group: "U16", gender: "boys" as const, tier: "ECNL-RL" };
  assert.equal(clubShortName("Jacksonville FC"), "Jacksonville");
  assert.equal(clubShortName("Sporting SA JAX"), "Sporting SA JAX");
  assert.equal(teamSheetLabel(jacksonville), "U16 Boys RL · Jacksonville");
  assert.equal(tablePlace(5), "#5");
  assert.equal(tablePlace(null), null);
  const rows = [
    { id: 7, clubId: 4, logoUrl: "https://example.com/jax.png" },
    { id: 8, clubId: 4, logoUrl: "https://example.com/jax.png" },
    { id: 9, clubId: 5, logoUrl: "https://example.com/other.png" },
  ];
  assert.equal(sharedClubLogo(rows, [7, 8]), "https://example.com/jax.png");
  assert.equal(sharedClubLogo(rows, [7, 9]), null);
  assert.equal(sharedClubLogo(rows, []), null);
});

test("a multi-day showcase prints its event once on the earliest stop", () => {
  const phoenix = { competition_kind: "showcase" as const, event: "ECNL Phoenix" };
  const stops = buildStops([
    game({ id: 2, day: "2026-11-22", squad: girls, starts_at: "2026-11-22T18:00:00Z", ...phoenix }),
    game({ id: 1, day: "2026-11-20", squad: boys, starts_at: "2026-11-20T18:00:00Z", ...phoenix }),
    game({ id: 3, day: "2026-11-21", squad: boys, competition_kind: "conference", event: "Florida", venue_key: "home", complex_name: "Home" }),
  ]);
  assert.equal(stops.find((stop) => stop.day === "2026-11-20")?.eventLabel, "ECNL Phoenix");
  assert.equal(stops.find((stop) => stop.day === "2026-11-22")?.eventLabel, null);
  assert.equal(stops.find((stop) => stop.day === "2026-11-20")?.kickoffs[0]?.kind, "showcase");
  assert.equal(stops.find((stop) => stop.day === "2026-11-21")?.kickoffs[0]?.kind, "conference");
  assert.equal(stops.find((stop) => stop.day === "2026-11-21")?.eventLabel, null);
});

test("one national game is badged without a trip title, and a missing kind stays conference", () => {
  const alone = buildStops([
    game({ id: 1, day: "2026-11-20", squad: boys, competition_kind: "playoff", event: "ECNL Playoffs" }),
  ]);
  assert.equal(alone[0]?.eventLabel, null);
  assert.equal(alone[0]?.kickoffs[0]?.kind, "playoff");
  const missing = buildStops([
    game({ id: 1, day: "2026-11-20", squad: boys, event: "ECNL Phoenix" }),
    game({ id: 2, day: "2026-11-21", squad: girls, event: "ECNL Phoenix" }),
  ]);
  assert.equal(missing[0]?.eventLabel, null);
  assert.equal(missing[0]?.kickoffs[0]?.kind, "conference");
  const apart = buildStops([
    game({ id: 1, day: "2026-11-20", squad: boys, competition_kind: "tournament", event: "West Coast Super Cup", venue_key: "cup" }),
    game({ id: 2, day: "2026-12-20", squad: girls, competition_kind: "tournament", event: "West Coast Super Cup", venue_key: "cup" }),
  ]);
  assert.equal(apart.every((stop) => stop.eventLabel == null), true);
  assert.equal(apart[0]?.kickoffs[0]?.kind, "tournament");
});

test("games at the same complex on the same day share one row", () => {
  const stops = buildStops([
    game({ id: 1, day: "2026-11-28", squad: boys }),
    game({ id: 2, day: "2026-11-28", squad: girls, field_name: "Field 2" }),
  ]);
  assert.equal(stops.length, 1);
  assert.equal(stops[0]?.kickoffs.length, 2);
});
