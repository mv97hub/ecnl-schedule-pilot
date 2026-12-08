import assert from "node:assert/strict";
import { test } from "node:test";

import { ageGroupsFor, clubsQuery, divisionChipLabel, favoriteSlotLabel, leagueOfTier, leagueQuery, predictedQuery, standingsQuery, tableLeagueLabel, teamsQuery, tierLabel, tiersFor } from "./leagues.ts";

test("league comes from tier and ECNL stays the default", () => {
  assert.equal(leagueOfTier("MLS-NEXT"), "MLS NEXT");
  assert.equal(leagueOfTier("MLS-NEXT-2"), "MLS NEXT");
  assert.equal(leagueOfTier("ECNL"), "ECNL");
  assert.equal(leagueOfTier("ECNL-RL"), "ECNL");
  assert.equal(leagueOfTier(undefined), "ECNL");
  assert.equal(leagueQuery("ECNL"), undefined);
  assert.equal(leagueQuery("MLS NEXT"), "mls-next");
});

test("MLS ages have no birth year and ECNL ages keep theirs", () => {
  assert.deepEqual(tiersFor("MLS NEXT"), ["MLS-NEXT", "MLS-NEXT-2"]);
  assert.equal(tierLabel("MLS-NEXT"), "League");
  assert.equal(tierLabel("MLS-NEXT-2"), "Academy");
  assert.equal(tierLabel("ECNL-RL"), "ECNL-RL");
  assert.deepEqual(
    ageGroupsFor("boys", "MLS NEXT").map((item) => item.label),
    ["U13", "U14", "U15", "U16", "U17", "U19"],
  );
  assert.equal(ageGroupsFor("girls")[0]?.label, "U13 / G2013");
});

test("a saved favorite label includes the club and the league name", () => {
  const sporting = { name: "Sporting SA JAX", age_group: "U13", gender: "boys" as const };
  assert.equal(favoriteSlotLabel({ ...sporting, tier: "MLS-NEXT" }), "B U13 Sporting SA JAX · MLS Next");
  assert.equal(favoriteSlotLabel({ ...sporting, age_group: "U18/19", tier: "ECNL" }), "B U18/19 Sporting SA JAX · ECNL");
  assert.equal(favoriteSlotLabel({ ...sporting, age_group: "U14", gender: "girls", tier: "ECNL" }), "G U14 Sporting SA JAX · ECNL");
  assert.equal(favoriteSlotLabel({ ...sporting, age_group: "U17", tier: "ECNL-RL" }), "B U17 Sporting SA JAX · ECNL RL");
  assert.equal(
    favoriteSlotLabel({ name: "Jacksonville FC", age_group: "U13", gender: "boys", tier: "MLS-NEXT-2" }),
    "B U13 Jacksonville FC · Academy",
  );
  assert.doesNotMatch(favoriteSlotLabel({ ...sporting, tier: "MLS-NEXT" }), /\bLeague\b/);
});

test("division chips name the four leagues and keep age and conference", () => {
  assert.equal(divisionChipLabel({ tier: "ECNL", age_group: "U13", conference: "Florida" }), "ECNL U13 Florida");
  assert.equal(divisionChipLabel({ tier: "ECNL-RL", age_group: "U16", conference: "Florida - North" }), "ECNL RL U16 Florida - North");
  assert.equal(divisionChipLabel({ tier: "ECNL RL", age_group: "U16", conference: "Florida" }), "ECNL RL U16 Florida");
  assert.equal(divisionChipLabel({ tier: "MLS-NEXT", age_group: "U16", conference: "Florida" }), "MLS Next U16 Florida");
  assert.equal(divisionChipLabel({ tier: "MLS NEXT", age_group: "U15", conference: "Texas" }), "MLS Next U15 Texas");
  assert.equal(divisionChipLabel({ tier: "MLS-NEXT-2", age_group: "U13", conference: "Florida" }), "Academy U13 Florida");
  assert.equal(tableLeagueLabel(undefined), "ECNL");
  assert.equal(tableLeagueLabel("not-a-league"), "ECNL");
});

test("team id lookups stay on the query the installed app sends", () => {
  assert.equal(teamsQuery({ ids: [4, 9], gender: "boys", league: "mls-next" }), "ids=4%2C9&gender=boys");
  assert.equal(teamsQuery({ q: "surf", gender: "girls", ageGroup: "U15" }), "q=surf&age_group=U15&gender=girls");
  assert.equal(teamsQuery({ gender: "boys", ageGroup: "U19", league: "mls-next" }), "age_group=U19&gender=boys&league=mls-next");
});

test("club and standings queries add league only for MLS", () => {
  assert.equal(clubsQuery("jax"), "q=jax&all=true");
  assert.equal(clubsQuery("jax", "mls-next"), "q=jax&all=true&league=mls-next");
  assert.equal(clubsQuery(), "all=true");
  assert.equal(standingsQuery("Southeast", "ECNL", "U15", "boys"), "conference=Southeast&tier=ECNL&age_group=U15&gender=boys&mode=official");
  assert.equal(
    standingsQuery("Florida", "MLS-NEXT", "U19", "boys"),
    "conference=Florida&tier=MLS-NEXT&age_group=U19&gender=boys&mode=official&league=mls-next",
  );
  assert.equal(predictedQuery("Texas", "ECNL-RL", "U16", "girls"), "conference=Texas&tier=ECNL-RL&age_group=U16&gender=girls");
  assert.equal(
    predictedQuery("Heartland", "MLS-NEXT-2", "U17", "boys"),
    "conference=Heartland&tier=MLS-NEXT-2&age_group=U17&gender=boys&league=mls-next",
  );
});
