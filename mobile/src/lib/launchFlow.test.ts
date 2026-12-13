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

test("favorites chooser puts Done after the club list and team picks", () => {
  const editor = readFileSync(new URL("../components/FavoritesEditor.tsx", import.meta.url), "utf8");
  const onboarding = readFileSync(new URL("../app/onboarding.tsx", import.meta.url), "utf8");
  const profile = readFileSync(new URL("../app/favorites.tsx", import.meta.url), "utf8");
  const teams = editor.indexOf(">Teams<");
  const club = editor.indexOf(">CLUB<");
  const clubTeams = editor.indexOf("Teams in this club");
  assert.ok(teams > 0 && teams < club && club < clubTeams);
  assert.doesNotMatch(editor, /GoldButton|onDone|doneLabel/);
  assert.doesNotMatch(editor, /Search the league|Team name|setGender|setLeague/);
  const editorUse = onboarding.indexOf("<FavoritesEditor");
  const done = onboarding.indexOf('GoldButton label="Done"');
  const disclaimer = onboarding.indexOf("{APP_DESCRIPTION}");
  const legal = onboarding.indexOf("<LegalLinks");
  assert.ok(editorUse > 0 && editorUse < done && done < disclaimer && disclaimer < legal);
  assert.match(onboarding, /Pick a favorite club and up to 4 teams\./);
  const theme = readFileSync(new URL("../theme.ts", import.meta.url), "utf8");
  assert.match(theme, /schedule companion for ECNL and MLS Next families\. It is not affiliated with, endorsed by, or sponsored by ECNL or MLS Next\./);
  assert.doesNotMatch(onboarding, /Slot 1 is the default/);
  assert.doesNotMatch(onboarding, /Skip for now|setStep/);
  assert.doesNotMatch(profile, /Team calendar/);
});

test("choosing a club clears the search and the steps sit above the club and its teams", () => {
  const editor = readFileSync(new URL("../components/FavoritesEditor.tsx", import.meta.url), "utf8");
  const onboarding = readFileSync(new URL("../app/onboarding.tsx", import.meta.url), "utf8");
  const favorites = readFileSync(new URL("../app/profile-favorites.tsx", import.meta.url), "utf8");
  assert.match(editor, /setClub\(String\(item\.id\)\);\s*setClubDraft\(""\)/);
  assert.match(editor, /const clubResultsOpen = !clubId \|\| clubDraft\.trim\(\)\.length > 0/);
  assert.match(editor, /label="Clear club"/);
  assert.match(editor, /\{teamIds\.length\} \/ \{MAX_FAVORITE_TEAMS\}/);
  const step1 = editor.indexOf("1. Choose your club.");
  const club = editor.indexOf(">CLUB<");
  const heading = editor.indexOf("Teams in this club");
  const step2 = editor.indexOf("2. Select your favorite teams.");
  const save = editor.indexOf("selected ? removeTeam(squad.id) : addTeam(squad.id)");
  assert.ok(step1 > 0 && step1 < club && club < heading && heading < step2 && step2 < save);
  assert.doesNotMatch(editor, /Select your favorite club and teams to populate your home page/);
  assert.doesNotMatch(editor, /Choose your teams to save as favorites/);
  assert.match(onboarding, /keyboardShouldPersistTaps="always"/);
  assert.match(favorites, /keyboardShouldPersistTaps="always"/);
});

test("club search accepts typing after a club row press ends without finger-up", () => {
  const editor = readFileSync(new URL("../components/FavoritesEditor.tsx", import.meta.url), "utf8");
  const inputStart = editor.indexOf("<TextInput");
  const input = editor.slice(inputStart, editor.indexOf("/>", inputStart));
  assert.match(input, /value=\{clubDraft\}/);
  assert.match(input, /onChangeText=\{changeClubDraft\}/);
  assert.match(input, /onFocus=\{releaseClubSearch\}/);
  assert.match(editor, /if \(clubPressHeld\.current && clubResultsOpen\) return;/);
  assert.match(editor, /if \(!clubResultsOpen\) releaseClubSearch\(\)/);
  assert.match(editor, /function releaseClubSearch\(\) \{\s*clubPressHeld\.current = false;\s*\}/);
});
