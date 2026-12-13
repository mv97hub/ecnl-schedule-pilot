import assert from "node:assert/strict";
import { register } from "node:module";
import { test } from "node:test";

// Next typechecks extensionless imports. Node still needs the .ts file.
register("data:text/javascript," + encodeURIComponent(`
export async function resolve(specifier, context, nextResolve) {
  if ((specifier.startsWith("./") || specifier.startsWith("../")) && !/\\.[cm]?[jt]s$/.test(specifier)) {
    return nextResolve(specifier + ".ts", context);
  }
  return nextResolve(specifier, context);
}
`));

const { httpServerMetricAttributes, labelHttpRequest } = await import("./httpRoute.ts");

test("http route is a template and the query never becomes a label", () => {
  const schedule = labelHttpRequest("get", "/backend/teams/15/schedule?filter=all&authorization=Bearer%20secret");
  assert.equal(schedule.method, "GET");
  assert.equal(schedule.route, "/backend/[...path]");
  assert.equal(schedule.upstreamRoute, "/teams/{team_id}/schedule");
  const scheduleAttributes = httpServerMetricAttributes({ ...schedule, statusCode: 200 });
  assert.deepEqual(scheduleAttributes, {
    "http.request.method": "GET",
    "http.route": "/backend/[...path]",
    "http.response.status_code": 200,
    "upstream.route": "/teams/{team_id}/schedule",
  });
  assert.equal(JSON.stringify(scheduleAttributes).includes("Bearer"), false);
  assert.equal(JSON.stringify(scheduleAttributes).includes("15"), false);
  assert.equal(JSON.stringify(scheduleAttributes).includes("filter"), false);

  const catalog = labelHttpRequest("GET", "/backend/teams?ids=9,10");
  assert.equal(catalog.upstreamRoute, "/teams");
  assert.equal(JSON.stringify(httpServerMetricAttributes({ ...catalog, statusCode: 200 })).includes("ids="), false);

  assert.equal(labelHttpRequest("GET", "/logos/99").route, "/logos/[club_id]");
  assert.equal(labelHttpRequest("GET", "/clubs/1353-sporting").route, "/clubs/[id]");
  assert.equal(labelHttpRequest("GET", "/locations/tip").route, "/locations/tip");
  assert.equal(labelHttpRequest("GET", "/locations/riverside-park/tip?home=secret").route, "/locations/[venueKey]/tip");
  assert.equal(labelHttpRequest("GET", "/api/og/h2h?team_a_id=1&team_b_id=2").route, "/api/og/h2h");
  assert.equal(labelHttpRequest("GET", "/_next/static/chunks/app/page-abc.js").route, "/_next/static");
  assert.equal(labelHttpRequest("GET", "/_next/image?url=%2Flogo.png&w=64").route, "/_next/image");
  assert.equal(labelHttpRequest("POST", "/not-a-page/99").route, "other");
  assert.equal(labelHttpRequest("GET", "/clubs/foo%3Fcode=secret").route, "unknown");
  assert.equal(labelHttpRequest("TRACE", "/standings").method, "OTHER");

  const callback = httpServerMetricAttributes({
    ...labelHttpRequest("GET", "/api/auth/google/callback?code=secret&state=secret"),
    statusCode: 302,
  });
  assert.equal(callback?.["http.route"], "/api/auth/google/callback");
  assert.equal(JSON.stringify(callback).includes("secret"), false);
  assert.equal(JSON.stringify(callback).includes("code="), false);
});
