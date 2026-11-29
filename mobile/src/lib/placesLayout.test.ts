import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const places = readFileSync(new URL("../app/(tabs)/places.tsx", import.meta.url), "utf8");
const detail = readFileSync(new URL("../components/PlaceDetail.tsx", import.meta.url), "utf8");

test("places puts the family tip above the map and the club tips last", () => {
  const add = places.indexOf("Add a Family Tip");
  const map = places.indexOf("<FieldMap");
  const tips = places.indexOf("Family tips");
  assert.ok(add > 0 && map > add && tips > map);
  assert.match(places, /<TipCounts/);
  assert.match(places, /label: "Amenities"/);
  const icons = readFileSync(new URL("./tipCounts.ts", import.meta.url), "utf8");
  assert.match(icons, /icon: "bed"/);
  assert.match(icons, /icon: "silverware-fork"/);
  assert.match(icons, /icon: "car"/);
  assert.match(icons, /icon: "ticket"/);
  assert.match(icons, /icon: "soccer"/);
  assert.doesNotMatch(icons, /cutlery|coffee/);
  assert.doesNotMatch(places, /["']Amen["']/);
  assert.doesNotMatch(places, /author_name/);
});

test("the field screen stacks the tip icons, scorecard, map, and lists", () => {
  const addTip = detail.indexOf('label="Add a family tip"');
  const counts = detail.indexOf("<TipCounts");
  const directions = detail.indexOf('label="Directions"');
  const scorecard = detail.indexOf(">Scorecard<");
  const map = detail.indexOf("<FieldMap");
  const stay = detail.indexOf(">Stay<");
  const restaurants = detail.indexOf(">Restaurants<");
  const tips = detail.indexOf(">Tips<");
  assert.ok(addTip > 0 && counts > addTip && directions > counts && scorecard > directions);
  assert.ok(map > scorecard && stay > map && restaurants > stay && tips > restaurants);
  assert.match(detail, /tipCounts\(place\.recommendations\)/);
  assert.match(detail, /<TipCounts[^>]*spread/);
  assert.doesNotMatch(detail, /\} Stay`|\} Restaurants`|\} Tips`/);
  assert.match(detail, />YOU</);
  assert.match(detail, />ALL</);
  assert.match(detail, /setStep\(0\)/);
  assert.match(detail, /accessibilityLabel="Search"/);
  assert.equal(detail.split('accessibilityLabel="Search"').length - 1, 1);
  assert.doesNotMatch(detail, /numberOfLines/);
  assert.match(detail, /icon="bed"/);
  assert.match(detail, /icon="cutlery"/);
  assert.match(detail, /icon="map-marker"/);
  assert.doesNotMatch(detail, /author_name/);
  const guide = readFileSync(new URL("../../../web/components/LocationsGuide.tsx", import.meta.url), "utf8");
  const field = readFileSync(new URL("../../../web/components/LocationDetail.tsx", import.meta.url), "utf8");
  assert.doesNotMatch(guide, /author_name/);
  assert.doesNotMatch(field, /author_name/);
});

test("the matchup header keeps the result and drops the explanatory line", () => {
  const matchup = readFileSync(new URL("../app/(tabs)/matchup.tsx", import.meta.url), "utf8");
  assert.match(matchup, /verdictSentence/);
  assert.doesNotMatch(matchup, /Tap either side to choose teams/);
  assert.doesNotMatch(matchup, /same gender\./);
});
