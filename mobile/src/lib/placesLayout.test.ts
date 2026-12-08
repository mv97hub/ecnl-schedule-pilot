import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const places = readFileSync(new URL("../app/(tabs)/places.tsx", import.meta.url), "utf8");
const detail = readFileSync(new URL("../components/PlaceDetail.tsx", import.meta.url), "utf8");

test("places shows one tab at a time and opens on the map", () => {
  assert.match(places, /useState<PlaceTab>\("maps"\)/);
  assert.match(places, /label: "Maps"/);
  assert.match(places, /label: "Fields"/);
  assert.match(places, /label: "Tips"/);
  assert.match(places, /label: "Ratings"/);
  assert.match(places, /idleColor=\{colors\.secondary\}/);
  assert.match(places, /setSection\("maps"\)/);
  assert.match(places, /<FieldMap/);
  assert.match(places, /Add a Family Tip/);
  assert.match(places, /Family tips/);
  assert.match(places, /No family tips for these fields yet\./);
  assert.match(places, /No ratings yet/);
  assert.match(places, /label: "Field quality"/);
  assert.match(places, /label: "Referees"/);
  assert.match(places, /label: "Parent vibe"/);
  assert.match(places, /label: "Parking"/);
  assert.match(places, /label: "Amenities"/);
  assert.doesNotMatch(places, /<TipCounts/);
  const mapBlock = between(places, 'section === "maps"', 'section === "fields"');
  assert.match(mapBlock, /<FieldMap/);
  assert.doesNotMatch(mapBlock, /Add a Family Tip|Family tips|Club Ratings|<TipCounts|No ratings yet/);
  const fieldsBlock = between(places, 'section === "fields"', 'section === "tips"');
  assert.match(fieldsBlock, /Next game/);
  assert.match(fieldsBlock, /openField/);
  assert.doesNotMatch(fieldsBlock, /Add a Family Tip|Club Ratings|<TipCounts/);
  const tipsBlock = between(places, 'section === "tips"', 'section === "ratings"');
  assert.match(tipsBlock, /Add a Family Tip/);
  assert.match(tipsBlock, /<ClubThings/);
  assert.doesNotMatch(tipsBlock, /<FieldMap|<ClubRatings/);
  const ratingsBlock = places.slice(places.indexOf('section === "ratings"'));
  assert.match(ratingsBlock, /<ClubRatings/);
  assert.doesNotMatch(ratingsBlock, /<FieldMap|Add a Family Tip/);
  const links = readFileSync(new URL("../components/GameLinks.tsx", import.meta.url), "utf8");
  const schedules = readFileSync(new URL("../app/(tabs)/schedules.tsx", import.meta.url), "utf8");
  const paths = readFileSync(new URL("./finishSignIn.ts", import.meta.url), "utf8");
  assert.match(paths, /function clubPlacesPath/);
  assert.match(paths, /open=/);
  assert.match(links, /clubPlacesPath/);
  assert.match(schedules, /clubPlacesPath/);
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

function between(source: string, start: string, end: string): string {
  const from = source.indexOf(start);
  const to = source.indexOf(end, from + start.length);
  assert.ok(from >= 0 && to > from, `${start} before ${end}`);
  return source.slice(from, to);
}

test("add a rating sits under the scores and saves through the existing rate API", () => {
  const form = readFileSync(new URL("../components/AddRating.tsx", import.meta.url), "utf8");
  const screen = readFileSync(new URL("../app/rating.tsx", import.meta.url), "utf8");
  const appJson = readFileSync(new URL("../../app.json", import.meta.url), "utf8");
  for (const label of ["Field quality", "Referees", "Parent vibe", "Parking", "Amenities"]) {
    assert.equal(form.split(`label: "${label}"`).length - 1, 1);
  }
  assert.match(form, /postRating/);
  assert.match(form, /label=\{saving \? "Saving" : "Save"\}/);
  assert.doesNotMatch(form, /TextInput|HOTEL|RESTAURANT|SIDELINE_TIP/);
  assert.match(screen, /invalidateQueries\(\{ queryKey: \["locations", "club"\] \}\)/);
  assert.match(screen, /router\.back\(\)/);
  assert.match(appJson, /"version": "1\.1\.5"/);
  const clubRatings = places.slice(places.indexOf("function ClubRatings"), places.indexOf("function ClubThings"));
  assert.ok(clubRatings.indexOf("No ratings yet") < clubRatings.indexOf("CLUB_SCORES.map"));
  assert.ok(clubRatings.indexOf("CLUB_SCORES.map") < clubRatings.indexOf('label="Add a rating"'));
  assert.match(between(places, 'section === "ratings"', "function nextGameLine"), /\/rating\?club=/);
  assert.doesNotMatch(between(places, 'section === "maps"', 'section === "fields"'), /Add a rating|\/rating\?club=/);
  assert.doesNotMatch(between(places, 'section === "fields"', 'section === "tips"'), /Add a rating|\/rating\?club=/);
  assert.doesNotMatch(between(places, 'section === "tips"', 'section === "ratings"'), /Add a rating|\/rating\?club=/);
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
});

test("the matchup header keeps the edge bar and drops the verdict line", () => {
  const matchup = readFileSync(new URL("../app/(tabs)/matchup.tsx", import.meta.url), "utf8");
  assert.match(matchup, /const sentence = verdictSentence\(/);
  assert.match(matchup, /<EdgeMeter/);
  assert.doesNotMatch(matchup, />\{verdictSentence/);
  assert.doesNotMatch(matchup, /MATCHUP/);
  assert.doesNotMatch(matchup, /Tap either side to choose teams/);
  assert.doesNotMatch(matchup, /same gender\./);
});
