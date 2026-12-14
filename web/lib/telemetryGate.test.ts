import assert from "node:assert/strict";
import { register } from "node:module";
import { test } from "node:test";

import { cgroupCpuSeconds, cgroupCpuUsageSeconds } from "./cgroupCpu.ts";
import { cgroupBytes } from "./cgroupMemory.ts";
import { ACTIVE_TRACEPARENT } from "./traceparent.ts";
import { shouldExportTelemetry } from "../instrumentation.ts";

// Next typechecks extensionless imports. Node still needs the .ts file.
register("data:text/javascript," + encodeURIComponent(`
export async function resolve(specifier, context, nextResolve) {
  if ((specifier.startsWith("./") || specifier.startsWith("../")) && !/\\.[cm]?[jt]s$/.test(specifier)) {
    return nextResolve(specifier + ".ts", context);
  }
  return nextResolve(specifier, context);
}
`));

test("cgroup memory skips a missing file, the word max, and a non-integer", () => {
  assert.equal(cgroupBytes("max"), undefined);
  assert.equal(cgroupBytes("  max  "), undefined);
  assert.equal(cgroupBytes(""), undefined);
  assert.equal(cgroupBytes("nope"), undefined);
  assert.equal(cgroupBytes("42"), 42);
  assert.equal(cgroupBytes("  2048\n"), 2048);
  assert.equal(cgroupBytes("99999999999999999999"), undefined);
});

test("cgroup cpu reads usage_usec and skips a missing stat", () => {
  assert.equal(cgroupCpuSeconds("usage_usec 2500000\nuser_usec 1\nsystem_usec 1\n"), 2.5);
  assert.equal(cgroupCpuSeconds("usage_usec 0\n"), 0);
  assert.equal(cgroupCpuSeconds("user_usec 1\n"), undefined);
  assert.equal(cgroupCpuSeconds("usage_usec nope\n"), undefined);
  assert.equal(cgroupCpuSeconds(""), undefined);
  assert.equal(cgroupCpuUsageSeconds("/tmp/ecnl-no-such-cgroup/cpu.stat"), undefined);
});

test("telemetry stays off unless the Node runtime has an OTLP endpoint", () => {
  assert.equal(shouldExportTelemetry({ NEXT_RUNTIME: "nodejs", OTEL_EXPORTER_OTLP_ENDPOINT: "https://example.test/otlp" }), true);
  assert.equal(shouldExportTelemetry({ NEXT_RUNTIME: "nodejs", OTEL_EXPORTER_OTLP_ENDPOINT: "   " }), false);
  assert.equal(shouldExportTelemetry({ NEXT_RUNTIME: "nodejs" }), false);
  assert.equal(shouldExportTelemetry({ NEXT_RUNTIME: "edge", OTEL_EXPORTER_OTLP_ENDPOINT: "https://example.test/otlp" }), false);
  assert.equal(shouldExportTelemetry({}), false);
});

test("register returns without installing a traceparent reader when the endpoint is unset", async () => {
  const previousEndpoint = process.env.OTEL_EXPORTER_OTLP_ENDPOINT;
  const previousRuntime = process.env.NEXT_RUNTIME;
  const globals = globalThis as Record<string, unknown>;
  const previousReader = globals[ACTIVE_TRACEPARENT];
  delete process.env.OTEL_EXPORTER_OTLP_ENDPOINT;
  process.env.NEXT_RUNTIME = "nodejs";
  delete globals[ACTIVE_TRACEPARENT];
  try {
    const { register } = await import("../instrumentation.ts");
    await register();
    assert.equal(globals[ACTIVE_TRACEPARENT], undefined);
  } finally {
    if (previousEndpoint === undefined) delete process.env.OTEL_EXPORTER_OTLP_ENDPOINT;
    else process.env.OTEL_EXPORTER_OTLP_ENDPOINT = previousEndpoint;
    if (previousRuntime === undefined) delete process.env.NEXT_RUNTIME;
    else process.env.NEXT_RUNTIME = previousRuntime;
    if (previousReader === undefined) delete globals[ACTIVE_TRACEPARENT];
    else globals[ACTIVE_TRACEPARENT] = previousReader;
  }
});
