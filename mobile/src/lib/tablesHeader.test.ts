import assert from "node:assert/strict";
import { register } from "node:module";
import { test } from "node:test";
import type { TablesHeaderTeam } from "./tablesHeader.ts";

// The app import is extensionless so tsc accepts it. Node tests still need the .ts file.
register("data:text/javascript," + encodeURIComponent(`
export async function resolve(specifier, context, nextResolve) {
  if ((specifier.startsWith("./") || specifier.startsWith("../")) && !/\\.[cm]?[jt]s$/.test(specifier)) {
    return nextResolve(specifier + ".ts", context);
  }
  return nextResolve(specifier, context);
}
`));

const { tablesDivisionOf, tablesHeaderTeam } = await import("./tablesHeader.ts");

const premier: TablesHeaderTeam = {
  id: 47,
  name: "Florida Premier FC",
  logo_url: "https://www.premiergamedayhq.com/logos/2731",
  age_group: "U13",
  conference: "ECNL Boys Florida",
  tier: "ECNL",
  gender: "boys",
};

const kraze: TablesHeaderTeam = {
  id: 4533,
  name: "Florida Kraze Krush",
  logo_url: "https://www.premiergamedayhq.com/logos/379",
  age_group: "U17",
  conference: "ECNL RL Girls Florida - North",
  tier: "ECNL-RL",
  gender: "girls",
};

const favorites = [premier, kraze];

test("more than the first favorite gets a crest in the tables header", () => {
  const first = tablesHeaderTeam(tablesDivisionOf(premier), premier, favorites);
  const second = tablesHeaderTeam(tablesDivisionOf(kraze), premier, favorites);
  assert.equal(first?.logo_url, premier.logo_url);
  assert.equal(second?.id, kraze.id);
  assert.equal(second?.logo_url, kraze.logo_url);
  assert.notEqual(second?.logo_url, first?.logo_url);
});

test("the selected favorite keeps its crest when that division is on screen", () => {
  const header = tablesHeaderTeam(tablesDivisionOf(kraze), kraze, favorites);
  assert.equal(header?.logo_url, kraze.logo_url);
});

test("a favorite with no crest still owns the header so the initials circle can show", () => {
  const blank = { ...kraze, logo_url: "  " };
  const header = tablesHeaderTeam(tablesDivisionOf(blank), premier, [premier, blank]);
  assert.equal(header?.id, blank.id);
  assert.equal(header?.name, blank.name);
});
