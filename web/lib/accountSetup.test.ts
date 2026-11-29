import assert from "node:assert/strict";
import { test } from "node:test";

import { destinationAfterSignIn, isAccountSetup, SETUP_ADDRESS, SETUP_FAVORITES } from "./accountSetup.ts";

test("a new account starts at favorites, then the home address", () => {
  assert.equal(destinationAfterSignIn(true, "/"), SETUP_FAVORITES);
  assert.equal(destinationAfterSignIn(true, "/locations/field"), SETUP_FAVORITES);
  assert.equal(SETUP_FAVORITES, "/profile/favorites?setup=1");
  assert.equal(SETUP_ADDRESS, "/profile/address?setup=1");
});

test("a returning account keeps the path it asked for", () => {
  assert.equal(destinationAfterSignIn(false, "/"), "/");
  assert.equal(destinationAfterSignIn(false, "/locations/field"), "/locations/field");
  assert.equal(isAccountSetup("1"), true);
  assert.equal(isAccountSetup(null), false);
});
