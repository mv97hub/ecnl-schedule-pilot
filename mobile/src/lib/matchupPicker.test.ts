import assert from "node:assert/strict";
import { register } from "node:module";
import { test } from "node:test";

// The app import is extensionless so tsc accepts it. Node tests still need the .ts file.
register("data:text/javascript," + encodeURIComponent(`
export async function resolve(specifier, context, nextResolve) {
  if ((specifier.startsWith("./") || specifier.startsWith("../")) && !/\\.[cm]?[jt]s$/.test(specifier)) {
    return nextResolve(specifier + ".ts", context);
  }
  return nextResolve(specifier, context);
}
`));

const { CONFERENCES } = await import("./leagues.ts");
const { filterMatchupTeams, pickerConferences } = await import("./matchupPicker.ts");

const sporting = [
  { id: 1, name: "Sporting Lexington", age_group: "U13", conference: "ECNL Boys Ohio Valley", tier: "ECNL" },
  { id: 2, name: "Santa Clara", age_group: "U16", conference: "Northern Cal", tier: "ECNL" },
  { id: 3, name: "Sporting California USA", age_group: "U16", conference: "Florida", tier: "ECNL" },
  { id: 4, name: "Sporting California USA", age_group: "U16", conference: "ECNL RL Boys Florida - North", tier: "ECNL-RL" },
  { id: 5, name: "Sporting California USA RL", age_group: "U16", conference: "Florida - North", tier: "ECNL-RL" },
  { id: 6, name: "Sporting California USA RL", age_group: "U15", conference: "Florida - North", tier: "ECNL-RL" },
  { id: 7, name: "Navy RL", age_group: "U16", conference: "Florida - North", tier: "ECNL-RL" },
  { id: 8, name: "Red RL", age_group: "U16", conference: "Florida", tier: "ECNL-RL" },
  { id: 9, name: "Iowa", age_group: "U16", conference: "Heartland", tier: "ECNL-RL" },
  { id: 10, name: "Nebraska", age_group: "U14", conference: "Florida - North", tier: "ECNL-RL" },
  { id: 11, name: "Sporting Texas", age_group: "U15", conference: "Texas", tier: "MLS-NEXT" },
  { id: 12, name: "Sporting Florida", age_group: "U15", conference: "Florida", tier: "MLS-NEXT" },
  { id: 13, name: "Sporting Academy", age_group: "U15", conference: "Texas", tier: "MLS-NEXT-2" },
  { id: 14, name: "Sporting Older", age_group: "U17", conference: "Texas", tier: "MLS-NEXT" },
];

test("ECNL RL, conference, and age narrow the matchup list", () => {
  const options = pickerConferences("ECNL", sporting, "ECNL-RL");
  for (const name of CONFERENCES) assert.ok(options.includes(name), name);
  const florida = options.indexOf("Florida");
  assert.equal(options[florida + 1], "Florida - North");
  assert.equal(pickerConferences("ECNL", sporting, "ECNL").includes("Florida - North"), false);

  const division = filterMatchupTeams(sporting, {
    league: "ECNL",
    tier: "ECNL-RL",
    conference: "Florida - North",
    ageGroup: "U16",
  });
  assert.deepEqual(
    division.map((team) => team.id),
    [4, 5, 7],
  );

  const named = filterMatchupTeams(sporting, {
    league: "ECNL",
    tier: "ECNL-RL",
    conference: "Florida - North",
    ageGroup: "U16",
    query: "  sporting  ",
  });
  assert.deepEqual(
    named.map((team) => team.name),
    ["Sporting California USA", "Sporting California USA RL"],
  );
});

test("MLS Next uses League or Academy plus age and ignores ECNL conferences", () => {
  assert.deepEqual(pickerConferences("MLS NEXT", sporting, "MLS-NEXT"), []);
  assert.deepEqual(pickerConferences("MLS NEXT", sporting, "MLS-NEXT-2"), []);

  const league = filterMatchupTeams(sporting, {
    league: "MLS NEXT",
    tier: "MLS-NEXT",
    ageGroup: "U15",
    conference: "Florida - North",
  });
  assert.deepEqual(
    league.map((team) => team.id),
    [11, 12],
  );

  const academy = filterMatchupTeams(sporting, {
    league: "MLS NEXT",
    tier: "MLS-NEXT-2",
    ageGroup: "U15",
    conference: "Florida",
  });
  assert.deepEqual(
    academy.map((team) => team.name),
    ["Sporting Academy"],
  );
});
