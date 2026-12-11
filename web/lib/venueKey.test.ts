import assert from "node:assert/strict";
import { test } from "node:test";

import { cleanVenueForGeocoding, makeVenueKey } from "./venueKey.ts";

test("peels a trailing dash-number only when the name ends in field, pitch, or court", () => {
  assert.equal(cleanVenueForGeocoding("Central Park #3"), "Central Park");
  assert.equal(cleanVenueForGeocoding("Matt Park - Field 2"), "Matt Park");
  assert.equal(cleanVenueForGeocoding("IMG Academy Field - 11"), "IMG Academy Field");
  assert.equal(cleanVenueForGeocoding("IMG Academy Field – 11"), "IMG Academy Field");
  assert.equal(cleanVenueForGeocoding("IMG Academy Fields - 4"), "IMG Academy Fields");
  assert.equal(cleanVenueForGeocoding("Crocker Amazon Soccer Field - 5"), "Crocker Amazon Soccer Field");
  assert.equal(cleanVenueForGeocoding("Station - 12"), "Station - 12");
  assert.equal(cleanVenueForGeocoding("Legends FC - Del Mar"), "Legends FC - Del Mar");
  assert.equal(cleanVenueForGeocoding("Atlanta United Training Ground - 5"), "Atlanta United Training Ground - 5");
  assert.equal(cleanVenueForGeocoding("McNamara Park - 11v11"), "McNamara Park - 11v11");
  assert.equal(cleanVenueForGeocoding("TBD"), "TBD");
});

test("the numbered IMG key is the parent key", () => {
  assert.equal(
    makeVenueKey("IMG Academy Field - 11", "South Bradenton", "FL"),
    "img academy field|south bradenton|FL",
  );
  assert.equal(
    makeVenueKey("Atlanta United Training Ground - 5", "Atlanta", "GA"),
    "atlanta united training ground - 5|atlanta|GA",
  );
});
