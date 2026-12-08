import assert from "node:assert/strict";
import { register } from "node:module";
import { test } from "node:test";

// Next typechecks extensionless imports. Node still needs the .ts file, so resolve that after this file loads.
register("data:text/javascript," + encodeURIComponent(`
export async function resolve(specifier, context, nextResolve) {
  if ((specifier.startsWith("./") || specifier.startsWith("../")) && !/\\.[cm]?[jt]s$/.test(specifier)) {
    return nextResolve(specifier + ".ts", context);
  }
  return nextResolve(specifier, context);
}
`));

const { homeChipLabel, homeFilterTeams, homeMatchupHref } = await import("./homeTeams.ts");

const ecnl = { id: 1, name: "Florida Kraze Krush", age_group: "U13", gender: "boys" as const, tier: "ECNL" };
const rl = { id: 2, name: "Florida Kraze Krush", age_group: "U13", gender: "boys" as const, tier: "ECNL-RL" };
const older = { id: 3, name: "Florida Kraze Krush", age_group: "U16", gender: "boys" as const, tier: "ECNL" };

test("a home chip is sex, age, full name, then RL or AC", () => {
  assert.equal(homeChipLabel(ecnl), "B U13 Florida Kraze Krush");
  assert.equal(homeChipLabel(older), "B U16 Florida Kraze Krush");
  assert.equal(homeChipLabel(rl), "B U13 Florida Kraze Krush RL");
  assert.equal(homeChipLabel({ ...rl, gender: "girls", age_group: "U16" }), "G U16 Florida Kraze Krush RL");
  assert.equal(homeChipLabel({ ...rl, tier: "ECNL RL" }), "B U13 Florida Kraze Krush RL");
  assert.equal(homeChipLabel({ ...ecnl, name: "Jacksonville", age_group: "U13", tier: "MLS-NEXT-2" }), "B U13 Jacksonville AC");
  assert.equal(homeChipLabel({ ...ecnl, tier: "MLS-NEXT" }), "B U13 Florida Kraze Krush");
});

test("filter chips keep every listed squad, including ECNL-RL", () => {
  const teams = homeFilterTeams([ecnl, rl, older], []);
  assert.deepEqual(
    teams.map((team) => homeChipLabel(team)),
    ["B U13 Florida Kraze Krush", "B U13 Florida Kraze Krush RL", "B U16 Florida Kraze Krush"],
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
  assert.equal(homeChipLabel(teams[2]), "B U13 Florida Kraze Krush RL");
});
