import assert from "node:assert/strict";
import { register } from "node:module";
import { test } from "node:test";
import type { BlankCityLocation, FieldGaps, GapGame, GapPages } from "./adminFieldGaps.ts";

await register(new URL("./aliasHook.mjs", import.meta.url).href, import.meta.url);

const {
  MAX_GAPS_BYTES,
  PAGE_SIZE,
  blankCityPinPoint,
  fieldGapsHref,
  fieldGapsPage,
  gapPageNumber,
  parseFieldGapsBody,
  readFieldGaps,
  takeLimitedBytes,
} = await import("./adminFieldGaps.ts");

const pages: GapPages = { blank: 2, complex: 1, tbd: 1 };

function game(id: number): GapGame {
  return {
    id,
    name: `Game ${String(id).padStart(3, "0")}`,
    city: "",
    state: "",
    kickoff: "2026-09-01T18:00:00Z",
  };
}

function location(index: number, state = ""): BlankCityLocation {
  return { name: `Place ${String(index).padStart(3, "0")}`, game_count: 2, state };
}

function payload(count: number, total: number): unknown {
  const places = Array.from({ length: count }, (_, index) => location(index + 1, index === 0 ? "FL" : ""));
  const rows = Array.from({ length: count }, (_, index) => game(index + 1));
  return {
    page_size: PAGE_SIZE,
    blank_city_locations: { total, page: 1, rows: places },
    unpinned_complexes: {
      total: 1,
      page: 1,
      rows: [
        {
          venue_key: "probe gap park|tampa|FL",
          name: "Probe Gap Park",
          city: "Tampa",
          state: "FL",
          game_count: 2,
        },
      ],
    },
    tbd_games: { total, page: 1, rows },
  };
}

test("one page is 50 rows and the heading keeps the full count", () => {
  const gaps = readFieldGaps(payload(80, 10_600));
  assert.ok(gaps);
  assert.equal(gaps.blank_city_locations.rows.length, PAGE_SIZE);
  assert.equal(gaps.blank_city_locations.total, 10_600);
  assert.equal(gaps.tbd_games.rows.length, PAGE_SIZE);
  assert.equal(gaps.blank_city_locations.rows[0]?.name, "Place 001");
  assert.equal(gaps.blank_city_locations.rows[0]?.game_count, 2);
  assert.equal(gaps.blank_city_locations.rows[0]?.state, "FL");
  assert.equal(gaps.blank_city_locations.rows.at(-1)?.name, "Place 050");

  const html = fieldGapsPage(gaps, false, null, { blank: 1, complex: 1, tbd: 1 });
  assert.equal(html.includes("Place 001"), true);
  assert.equal(html.includes("Place 050"), true);
  assert.equal(html.includes("Place 051"), false);
  assert.equal(html.includes("Place 080"), false);
  assert.equal(html.includes("MLS games with a blank city"), false);
  assert.match(html, /MLS locations with a blank city \(10,600\)/);
  assert.match(html, /name="action" value="city"/);
  assert.match(html, /name="location" value="Place 001"/);
  assert.match(html, /aria-label="City for Place 001"/);
  assert.match(html, /aria-label="State for Place 001" value="FL"/);
  assert.match(html, /TBD games \(10,600\)/);
  assert.match(html, /Showing 1–50 of 10,600/);
  assert.match(html, /Save manual pin/);
  assert.match(html, /name="venue_key" value="probe gap park\|tampa\|FL"/);
  assert.match(html, /name="point"/);
  assert.match(html, /A later lookup will not replace it/);
  assert.match(html, /sorted by games, most games first/);
  assert.match(html, /name="action" value="pin"/);
  assert.match(html, /name="longitude"/);
  assert.match(html, /name="latitude"/);
  assert.match(html, /placeholder="28\.400011, -81\.206240"/);
  assert.equal(html.includes('maxlength="40"'), false);
  assert.match(html, /Paste latitude, longitude into the longitude box or the latitude box/);
  assert.match(html, /Save pin/);
  assert.match(html, /name="pick_location" value="Place 001"/);
  assert.match(html, /name="pick_venue_key" value="probe gap park\|tampa\|FL"/);
  assert.match(html, /name="complex_name"/);
  assert.match(html, /Combine into one complex/);
});

test("the next page keeps the other lists on their current page", () => {
  const gaps = readFieldGaps(payload(1, 10_600)) as FieldGaps;
  const html = fieldGapsPage(gaps, false, null, pages);
  assert.match(html, /href="\/admin\/field-gaps\?blank_page=2&amp;tbd_page=2#tbd"/);
  assert.match(html, /href="\/admin\/field-gaps\?blank_page=3#blank-city"/);
  assert.match(html, /name="blank_page" value="2"/);
  assert.equal(fieldGapsHref(pages, "manual"), "/admin/field-gaps?blank_page=2&notice=manual");
});

test("a full bare list is not rendered", () => {
  const rows = Array.from({ length: 80 }, (_, index) => game(index + 1));
  assert.equal(
    readFieldGaps({
      page_size: PAGE_SIZE,
      blank_city_locations: rows,
      unpinned_complexes: [],
      tbd_games: rows,
    }),
    null,
  );
  const gamesAsLocations = readFieldGaps({
    page_size: PAGE_SIZE,
    blank_city_locations: { total: 3, page: 1, rows },
    unpinned_complexes: { total: 0, page: 1, rows: [] },
    tbd_games: { total: 0, page: 1, rows: [] },
  });
  assert.ok(gamesAsLocations);
  assert.equal(gamesAsLocations.blank_city_locations.rows.length, 0);
  assert.equal(gamesAsLocations.blank_city_locations.total, 3);
  const html = fieldGapsPage(gamesAsLocations, false, null, { blank: 1, complex: 1, tbd: 1 });
  assert.equal(html.includes("Game 001"), false);
  assert.match(html, /MLS locations with a blank city \(3\)/);
  assert.equal(parseFieldGapsBody(new Uint8Array(MAX_GAPS_BYTES + 1)), null);
});

test("the top pin box reads a Google Maps paste as latitude, then longitude", () => {
  assert.deepEqual(blankCityPinPoint("", "28.400011, -81.206240"), {
    latitude: "28.400011",
    longitude: "-81.206240",
  });
  assert.deepEqual(blankCityPinPoint("", "  28.400011,-81.206240  "), {
    latitude: "28.400011",
    longitude: "-81.206240",
  });
  assert.deepEqual(blankCityPinPoint("", "28.400011,\u00a0-81.206240"), {
    latitude: "28.400011",
    longitude: "-81.206240",
  });
  assert.deepEqual(blankCityPinPoint("28.400011,\u202f-81.206240", ""), {
    latitude: "28.400011",
    longitude: "-81.206240",
  });
  assert.deepEqual(blankCityPinPoint("", "30.09074022710416123456789, -81.56896571349351987654321"), {
    latitude: "30.09074022710416123456789",
    longitude: "-81.56896571349351987654321",
  });
  assert.deepEqual(blankCityPinPoint("30.09074022710416", "-81.56896571349351"), {
    latitude: "30.09074022710416",
    longitude: "-81.56896571349351",
  });
  assert.equal(blankCityPinPoint("10", "28.400011, -81.206240"), null);
  assert.equal(blankCityPinPoint("", "28.400011 -81.206240"), null);
  assert.equal(blankCityPinPoint("", "91, -81.206240"), null);
  assert.equal(blankCityPinPoint("", "28.400011, 181"), null);
  assert.equal(blankCityPinPoint("", ""), null);
});

test("page numbers stay inside the admin range", () => {
  assert.equal(gapPageNumber(null), 1);
  assert.equal(gapPageNumber("0"), 1);
  assert.equal(gapPageNumber("2"), 2);
  assert.equal(gapPageNumber("1.5"), 1);
  assert.equal(gapPageNumber("100001"), 100_000);
});

test("a stream stops once the body passes the cap", async () => {
  let pulls = 0;
  const stream = new ReadableStream<Uint8Array>({
    pull(controller) {
      pulls += 1;
      if (pulls > 3) {
        controller.error(new Error("read past the cap"));
        return;
      }
      controller.enqueue(new Uint8Array(200 * 1024));
    },
  });
  const bytes = await takeLimitedBytes(stream, MAX_GAPS_BYTES);
  assert.equal(bytes, null);
  assert.equal(pulls, 3);
});
