import assert from "node:assert/strict";
import { test } from "node:test";

import { mapRegion, type MapPoint } from "./fieldMap.ts";

const field: MapPoint = {
  id: "field",
  latitude: 26.536,
  longitude: -81.755,
  label: "FGCU",
  kind: "field",
};

test("one field pin starts on the neighborhood, not the state", () => {
  const region = mapRegion([field]);
  assert.ok(region);
  assert.equal(region.latitude, field.latitude);
  assert.equal(region.longitude, field.longitude);
  assert.ok(region.latitudeDelta <= 0.05);
  assert.ok(region.longitudeDelta <= 0.05);
  assert.ok(region.latitudeDelta >= 0.015);
});

test("a field and a nearby saved place stay in frame without a statewide zoom", () => {
  const hotel: MapPoint = {
    id: "stay-1",
    latitude: 26.6,
    longitude: -81.72,
    label: "Drury Inn",
    kind: "stay",
  };
  const region = mapRegion([field, hotel]);
  assert.ok(region);
  const latSpan = Math.abs(hotel.latitude - field.latitude);
  const lngSpan = Math.abs(hotel.longitude - field.longitude);
  assert.ok(region.latitudeDelta > latSpan);
  assert.ok(region.longitudeDelta > lngSpan);
  assert.ok(region.latitudeDelta < 0.5);
  assert.ok(region.longitudeDelta < 0.5);
  assert.ok(region.latitude > Math.min(field.latitude, hotel.latitude));
  assert.ok(region.latitude < Math.max(field.latitude, hotel.latitude));
});

test("no coordinates means no camera", () => {
  assert.equal(mapRegion([]), null);
});
