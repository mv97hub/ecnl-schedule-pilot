import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

test("signed-in preferences lists Favorite Teams, home address, the account card, then delete", () => {
  const screen = readFileSync(new URL("../app/favorites.tsx", import.meta.url), "utf8");
  const teams = screen.lastIndexOf('label="Favorite Teams"');
  const home = screen.indexOf('label="Home address"');
  const card = screen.indexOf("user.display_name");
  const signOut = screen.indexOf('GoldButton label="Sign out"');
  const remove = screen.indexOf('label="Delete account"');
  assert.doesNotMatch(screen, /label="Favorites"/);
  assert.ok(teams > 0 && teams < home && home < card && card < signOut && signOut < remove);
  assert.match(screen, /color: colors\.navy, fontSize: 17, fontWeight: "800" \}\}>Done</);
  assert.match(screen, /accessibilityLabel="Done" onPress=\{\(\) => router\.back\(\)\}/);
});

test("signed-out preferences opens favorite teams, then a sign-in pop-up with skip", () => {
  const screen = readFileSync(new URL("../app/favorites.tsx", import.meta.url), "utf8");
  const teams = screen.indexOf('label="Favorite Teams"');
  const signIn = screen.indexOf('label="Sign in"');
  assert.ok(teams > 0 && teams < signIn);
  assert.match(screen, /router\.push\("\/profile-favorites"/);
  assert.match(screen, /<SignInButtons from="profile" next=\{null\} \/>/);
  assert.match(screen, /label="Skip" onPress=\{\(\) => setSignInOpen\(false\)\}/);
  assert.doesNotMatch(screen, /FavoritesEditor|markSignInSeen|Skip sign-in/);
});

test("home address sheet closes from a navy Done button and still changes or clears", () => {
  const screen = readFileSync(new URL("../app/home-address.tsx", import.meta.url), "utf8");
  assert.match(screen, /color: colors\.navy, fontSize: 17, fontWeight: "700" \}\}>Done</);
  assert.match(screen, /onPress=\{\(\) => router\.back\(\)\}/);
  assert.match(screen, /label="Change"/);
  assert.match(screen, /onPress=\{\(\) => setEditing\(true\)\}/);
  assert.match(screen, /label="Clear"/);
  assert.match(screen, /onPress=\{\(\) => void clear\(\)\}/);
  const done = screen.indexOf(">Done<");
  const change = screen.indexOf('label="Change"');
  const clear = screen.indexOf('label="Clear"');
  assert.ok(done > 0 && done < change && change < clear);
});
