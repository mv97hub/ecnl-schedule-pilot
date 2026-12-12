import assert from "node:assert/strict";
import { test } from "node:test";

import { RATE_BOUND, sampledFlag, traceparent } from "./traceparent.ts";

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

test("a traceparent is still sent when the flag is unsampled", async () => {
  const header = await traceparent();
  assert.match(header, HEADER);
});
