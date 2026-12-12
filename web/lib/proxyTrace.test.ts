import assert from "node:assert/strict";
import { test } from "node:test";

import { forwardedRequestHeaders, proxyUpstream } from "./proxyTrace.ts";
import { upstreamRoute } from "./upstreamRoute.ts";

const TEMPLATES: Array<[string[], string]> = [
  [["teams"], "/teams"],
  [["teams", "15", "schedule"], "/teams/{team_id}/schedule"],
  [["standings"], "/standings"],
  [["standings", "predicted"], "/standings/predicted"],
  [["head-to-head"], "/head-to-head"],
  [["locations", "club"], "/locations/club"],
  [["locations", "detail"], "/locations/detail"],
  [["locations", "map", "club"], "/locations/map/club"],
  [["locations", "map", "field"], "/locations/map/field"],
  [["admin", "field-gaps"], "/admin/field-gaps"],
];

test("upstream.route is a template and never the raw path", () => {
  for (const [path, route] of TEMPLATES) {
    assert.equal(upstreamRoute(path), route);
  }
  assert.equal(upstreamRoute(["teams", "15"]), "other");
  assert.equal(upstreamRoute(["teams", "15", "schedule", "extra"]), "other");
  assert.equal(upstreamRoute(["locations", "rate"]), "other");
  assert.equal(upstreamRoute(["clubs", "1353-sporting"]), "other");
  assert.equal(upstreamRoute([]), "other");
  assert.equal(upstreamRoute(["teams", "15", "schedule"]).includes("15"), false);
});

test("traceparent and tracestate are forwarded and baggage is not", () => {
  const headers = forwardedRequestHeaders((name) => {
    if (name === "traceparent") return `00-${"ab".repeat(16)}-${"cd".repeat(8)}-01`;
    if (name === "tracestate") return "vendor=ok";
    if (name === "baggage") return "userId=9";
    if (name === "accept") return "application/json";
    if (name === "authorization") return "Bearer secret";
    return null;
  });
  assert.equal(headers.get("traceparent"), `00-${"ab".repeat(16)}-${"cd".repeat(8)}-01`);
  assert.equal(headers.get("tracestate"), "vendor=ok");
  assert.equal(headers.get("baggage"), null);
  assert.equal(headers.get("authorization"), null);
  assert.equal(headers.get("accept"), "application/json");
});

test("a missing traceparent still returns the upstream JSON", async () => {
  const headers = forwardedRequestHeaders(() => null);
  assert.equal(headers.has("traceparent"), false);
  assert.equal(headers.has("tracestate"), false);
  assert.equal(headers.has("baggage"), false);

  let seenTraceparent: string | null = "unset";
  const response = await proxyUpstream({
    target: new URL("http://127.0.0.1:8000/teams/15/schedule?filter=all"),
    method: "GET",
    headers,
    fetchImpl: async (_url, init) => {
      seenTraceparent = new Headers(init?.headers).get("traceparent");
      assert.equal(new Headers(init?.headers).get("baggage"), null);
      return new Response(JSON.stringify({ games: [{ id: 1 }] }), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    },
  });

  assert.equal(seenTraceparent, null);
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("content-type"), "application/json");
  assert.deepEqual(await response.json(), { games: [{ id: 1 }] });
});

test("a bad traceparent is forwarded and the upstream status is unchanged", async () => {
  const headers = forwardedRequestHeaders((name) => (name === "traceparent" ? "not-a-header" : null));
  const response = await proxyUpstream({
    target: new URL("http://127.0.0.1:8000/teams"),
    method: "GET",
    headers,
    fetchImpl: async () => new Response(JSON.stringify([]), { status: 200, headers: { "content-type": "application/json" } }),
  });
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), []);
});
