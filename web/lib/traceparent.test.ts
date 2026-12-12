import assert from "node:assert/strict";
import { test } from "node:test";

import { ACTIVE_TRACEPARENT, BROWSER_API_TRACEPARENT, RATE_BOUND, sampledFlag, traceHeaders, traceparent } from "./traceparent.ts";

const HEADER = /^00-[0-9a-f]{32}-[0-9a-f]{16}-(00|01)$/;

function traceIdWithLow(low: bigint): Uint8Array {
  const bytes = new Uint8Array(16);
  const hex = low.toString(16).padStart(16, "0");
  for (let index = 0; index < 8; index += 1) {
    bytes[8 + index] = Number.parseInt(hex.slice(index * 2, index * 2 + 2), 16);
  }
  return bytes;
}

test("the sample bound is TraceIdRatioBased 0.05 from SDK 1.46.1", () => {
  assert.equal(RATE_BOUND, 922337203685477632n);
  assert.equal(RATE_BOUND.toString(16), "ccccccccccccd00");
});

test("the flag is 01 only when the low 64 bits are strictly below the bound", () => {
  assert.equal(sampledFlag(traceIdWithLow(0n)), "01");
  assert.equal(sampledFlag(traceIdWithLow(RATE_BOUND - 1n)), "01");
  assert.equal(sampledFlag(traceIdWithLow(RATE_BOUND)), "00");
  assert.equal(sampledFlag(traceIdWithLow(RATE_BOUND + 1n)), "00");
});

test("a traceparent is still sent when the flag is unsampled", () => {
  const header = traceparent();
  assert.match(header, HEADER);
  const flags = header.slice(-2);
  assert.ok(flags === "00" || flags === "01");
});

test("an unsampled continued traceparent is sent unchanged and baggage is dropped", () => {
  const continued = `00-${"ab".repeat(16)}-${"cd".repeat(8)}-00`;
  const globals = globalThis as Record<string, unknown>;
  globals[ACTIVE_TRACEPARENT] = () => ({ traceparent: continued, tracestate: "vendor=ok" });
  try {
    const headers = traceHeaders({ baggage: "userId=1", accept: "application/json" }, "api", false);
    assert.equal(headers.get("traceparent"), continued);
    assert.equal(headers.get("tracestate"), "vendor=ok");
    assert.equal(headers.get("baggage"), null);
    assert.equal(headers.get("accept"), "application/json");
  } finally {
    delete globals[ACTIVE_TRACEPARENT];
  }
});

test("browser API calls follow the CORS gate and same-origin calls always send a header", () => {
  const browserApi = traceHeaders({ baggage: "enduser.id=1" }, "api", true);
  if (BROWSER_API_TRACEPARENT) {
    assert.match(browserApi.get("traceparent") ?? "", HEADER);
  } else {
    assert.equal(browserApi.get("traceparent"), null);
  }
  assert.equal(browserApi.get("baggage"), null);
  const browserSite = traceHeaders(undefined, "site", true);
  assert.match(browserSite.get("traceparent") ?? "", HEADER);
});
