import assert from "node:assert/strict";
import { test } from "node:test";

import { homeChipLabel, homeFilterTeams, homeMatchupHref } from "./homeTeams.ts";

const ecnl = { id: 1, name: "Florida Kraze Krush", age_group: "U13", gender: "boys" as const, tier: "ECNL" };
const rl = { id: 2, name: "Florida Kraze Krush", age_group: "U13", gender: "boys" as const, tier: "ECNL-RL" };
const older = { id: 3, name: "Florida Kraze Krush", age_group: "U16", gender: "boys" as const, tier: "ECNL" };

test("an ECNL chip stays age and side, and an RL chip says RL", () => {
  assert.equal(homeChipLabel(ecnl), "U13 Boys");
  assert.equal(homeChipLabel(older), "U16 Boys");
  assert.equal(homeChipLabel(rl), "U13 Boys RL");
  assert.equal(homeChipLabel(rl, { name: true }), "U13 Boys RL · Florida Kraze Krush");
  assert.equal(homeChipLabel({ ...rl, gender: "girls", age_group: "U16" }), "U16 Girls RL");
  assert.equal(homeChipLabel({ ...rl, tier: "ECNL RL" }), "U13 Boys RL");
});

test("filter chips keep every listed squad, including ECNL-RL", () => {
  const teams = homeFilterTeams([ecnl, rl, older], []);
  assert.deepEqual(
    teams.map((team) => homeChipLabel(team)),
    ["U13 Boys", "U13 Boys RL", "U16 Boys"],
  );
});

test("an MLS matchup link carries league=mls-next and an ECNL link does not", () => {
  assert.equal(homeMatchupHref(11, 22, "ECNL"), "/head-to-head?teamA=11&teamB=22");
  assert.equal(homeMatchupHref(11, 22, "ECNL-RL"), "/head-to-head?teamA=11&teamB=22");
  assert.equal(homeMatchupHref(11, 22, "MLS-NEXT"), "/head-to-head?teamA=11&teamB=22&league=mls-next");
  assert.equal(homeMatchupHref(11, 22, "MLS-NEXT-2"), "/head-to-head?teamA=11&teamB=22&league=mls-next");
});

test("an RL squad that only appears on a game still gets a chip", () => {
  const teams = homeFilterTeams([ecnl, older], [{ squad: rl }]);
  assert.deepEqual(teams.map((team) => team.id), [1, 3, 2]);
  assert.equal(homeChipLabel(teams[2]), "U13 Boys RL");
});
