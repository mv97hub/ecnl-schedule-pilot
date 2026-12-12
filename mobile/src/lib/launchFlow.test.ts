import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { destinationAfterSignIn } from "./launchFlow.ts";

test("first launch goes to the favorites chooser after sign-in or a downloaded account", () => {
  assert.equal(destinationAfterSignIn("gate", false, "empty", null), "/onboarding");
  assert.equal(destinationAfterSignIn("gate", false, "download", null), "/onboarding");
  assert.equal(destinationAfterSignIn("gate", false, "upload", null), "/onboarding");
  assert.equal(destinationAfterSignIn("gate", true, "download", null), "/(tabs)");
  assert.equal(destinationAfterSignIn("profile", true, "upload", null), null);
  assert.equal(destinationAfterSignIn("field", true, "same", "/place?venue_key=1"), "/place?venue_key=1");
});

test("launch sign-in stays first and skip opens the favorites chooser", () => {
  const gate = readFileSync(new URL("../app/index.tsx", import.meta.url), "utf8");
  const signIn = readFileSync(new URL("../app/sign-in.tsx", import.meta.url), "utf8");
  const seen = gate.indexOf('href="/sign-in"');
  const chooser = gate.indexOf('href="/onboarding"');
  assert.ok(seen > 0 && seen < chooser);
  assert.match(signIn, /Skip sign-in/);
  assert.match(signIn, /router\.replace\("\/onboarding"\)/);
});

test("favorites chooser leads with Done, then saved teams, then the club", () => {
  const editor = readFileSync(new URL("../components/FavoritesEditor.tsx", import.meta.url), "utf8");
  const onboarding = readFileSync(new URL("../app/onboarding.tsx", import.meta.url), "utf8");
  const profile = readFileSync(new URL("../app/favorites.tsx", import.meta.url), "utf8");
  const done = editor.indexOf("doneLabel");
  const teams = editor.indexOf(">Teams<");
  const club = editor.indexOf(">CLUB<");
  const clubTeams = editor.indexOf("Teams in this club");
  assert.ok(done > 0 && done < teams && teams < club && club < clubTeams);
  assert.doesNotMatch(editor, /Search the league|Team name|setGender|setLeague/);
  assert.match(onboarding, /FavoritesEditor onDone=\{finish\}/);
  assert.match(onboarding, /Pick a favorite club and up to 4 teams\./);
  assert.doesNotMatch(onboarding, /Slot 1 is the default/);
  assert.doesNotMatch(onboarding, /Skip for now|setStep/);
  assert.doesNotMatch(profile, /Team calendar/);
});
