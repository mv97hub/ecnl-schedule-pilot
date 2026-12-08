import assert from "node:assert/strict";
import { test } from "node:test";

import { divisionChipLabel, tableLeagueLabel } from "./leagues.ts";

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
