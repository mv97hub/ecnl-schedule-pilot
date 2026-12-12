import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

test("signed-in preferences lists Favorite Teams, home address, the account card, then delete", () => {
  const screen = readFileSync(new URL("../app/favorites.tsx", import.meta.url), "utf8");
  const teams = screen.lastIndexOf('label="Favorite Teams"');
  const home = screen.indexOf('label="Home address"');
  const card = screen.indexOf("user.display_name");
  const signOut = screen.indexOf("<AccountSignOut");
  const remove = screen.indexOf('label="Delete account"');
  assert.doesNotMatch(screen, /label="Favorites"/);
  assert.doesNotMatch(screen, /GoldButton label="Sign out"/);
  assert.ok(teams > 0 && teams < home && home < card && card < signOut && signOut < remove);
  assert.match(screen, /SheetDoneButton onPress=\{\(\) => router\.back\(\)\}/);
  assert.match(screen, /alignSelf: "flex-start", backgroundColor: colors\.white, borderWidth: 1, borderColor: colors\.navy/);
  assert.match(screen, /fontSize: 13, fontWeight: "600" \}\}>Sign out/);
});

test("signed-out preferences opens favorite teams, then a sign-in pop-up with skip", () => {
  const screen = readFileSync(new URL("../app/favorites.tsx", import.meta.url), "utf8");
  const teams = screen.indexOf('label="Favorite Teams"');
  const signIn = screen.indexOf('label="Sign in"');
  assert.ok(teams > 0 && teams < signIn);
  assert.match(screen, /router\.push\("\/profile-favorites"/);
  assert.match(screen, /<SignInButtons from="profile" next=\{null\} \/>/);
  assert.match(screen, /label="Skip" onPress=\{\(\) => setSignInOpen\(false\)\}/);
  assert.match(screen, /visible=\{signInOpen && !user\}/);
  assert.match(screen, /if \(user\) setSignInOpen\(false\)/);
  assert.doesNotMatch(screen, /FavoritesEditor|markSignInSeen|Skip sign-in/);
});

test("home address closes from the header Done pill and favorites Done follows the picks", () => {
  const home = readFileSync(new URL("../app/home-address.tsx", import.meta.url), "utf8");
  const favorites = readFileSync(new URL("../app/profile-favorites.tsx", import.meta.url), "utf8");
  const editor = readFileSync(new URL("../components/FavoritesEditor.tsx", import.meta.url), "utf8");
  const ui = readFileSync(new URL("../components/ui.tsx", import.meta.url), "utf8");
  const theme = readFileSync(new URL("../theme.ts", import.meta.url), "utf8");
  assert.match(home, /SheetDoneButton onPress=\{\(\) => router\.back\(\)\}/);
  assert.doesNotMatch(home, />Done</);
  assert.match(home, /label="Change"/);
  assert.match(home, /onPress=\{\(\) => setEditing\(true\)\}/);
  assert.match(home, /label="Clear"/);
  assert.match(home, /onPress=\{\(\) => void clear\(\)\}/);
  const done = home.indexOf("SheetDoneButton");
  const change = home.indexOf('label="Change"');
  const clear = home.indexOf('label="Clear"');
  assert.ok(done > 0 && done < change && change < clear);
  assert.match(favorites, /title: "Favorites"/);
  assert.match(favorites, /headerBackVisible: false/);
  assert.doesNotMatch(favorites, /SheetDoneButton|headerRight|headerLeft|headerBackTitle|\(tabs\)/);
  const editorStart = favorites.indexOf("<FavoritesEditor");
  const back = favorites.indexOf('label="Back"');
  const favoritesDone = favorites.indexOf('GoldButton label="Done"');
  assert.ok(editorStart > 0 && editorStart < back && back < favoritesDone);
  assert.match(favorites, /OutlineButton label="Back" onPress=\{close\}/);
  assert.match(favorites, /GoldButton label="Done" onPress=\{close\}/);
  const clubList = editor.indexOf(">CLUB<");
  const teamPicks = editor.indexOf("Teams in this club");
  assert.ok(clubList > 0 && teamPicks > clubList);
  assert.match(ui, /function SheetDoneButton/);
  assert.match(ui, /accessibilityLabel="Done"/);
  assert.match(ui, /backgroundColor: colors\.gold/);
  assert.match(ui, /color: colors\.navy, fontSize: 15, fontWeight: "800" \}\}>Done/);
  assert.match(theme, /gold: "#F2B705"/);
  assert.match(theme, /navy: "#14284B"/);
});
