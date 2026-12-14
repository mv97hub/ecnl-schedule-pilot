import { context, metrics, trace, TraceFlags, type Attributes, type Span } from "@opentelemetry/api";
import { AggregationTemporalityPreference } from "@opentelemetry/exporter-metrics-otlp-http";
import { OTLPMetricExporter } from "@opentelemetry/exporter-metrics-otlp-proto";
import { RuntimeNodeInstrumentation } from "@opentelemetry/instrumentation-runtime-node";
import { createAllowListAttributesProcessor, PeriodicExportingMetricReader } from "@opentelemetry/sdk-metrics";
import { registerOTel, type Configuration } from "@vercel/otel";

import { cgroupCpuUsageSeconds } from "./cgroupCpu";
import { cgroupLimitBytes, cgroupUsageBytes } from "./cgroupMemory";
import { httpServerMetricAttributes } from "./httpRoute";
import { setHttpRequestRecorder } from "./requestHook";
import { ACTIVE_TRACEPARENT } from "./traceparent";

const HTTP_METRIC_ATTRIBUTES = [
  "http.request.method",
  "http.route",
  "http.response.status_code",
  "upstream.route",
];

const URL_ATTRIBUTES = new Set(["url.full", "http.url", "http.target"]);

type RecordedSpan = Span & {
  name?: string;
  attributes?: Attributes;
};

let started = false;

function apiPropagateUrls(): RegExp[] {
  const origins = ["http://127.0.0.1:8000", "http://localhost:8000"];
  const configured = process.env.NEXT_PUBLIC_API_URL?.trim().replace(/\/$/, "");
  if (configured && !origins.includes(configured)) origins.push(configured);
  return origins.map((origin) => new RegExp(`^${origin.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`));
}

function redactSpan(span: RecordedSpan): void {
  if (typeof span.name === "string" && span.name.includes("?")) {
    span.updateName(span.name.slice(0, span.name.indexOf("?")));
  }
  const attributes = span.attributes;
  if (!attributes) return;
  for (const key of Object.keys(attributes)) {
    const lower = key.toLowerCase();
    if (
      lower === "url.query" ||
      lower.includes("authorization") ||
      lower.includes("cookie") ||
      lower.includes("apikey") ||
      lower.includes("api_key")
    ) {
      delete attributes[key];
      continue;
    }
    const value = attributes[key];
    if (URL_ATTRIBUTES.has(lower) && typeof value === "string" && value.includes("?")) {
      const stripped = value.slice(0, value.indexOf("?"));
      attributes[key] = stripped;
      span.setAttribute(key, stripped);
    }
  }
}

function publishActiveTraceparent(): void {
  const read = (): { traceparent: string; tracestate?: string } | undefined => {
    const span = trace.getSpan(context.active());
    if (!span) return undefined;
    const spanContext = span.spanContext();
    if (!spanContext.traceId || /^0+$/.test(spanContext.traceId)) return undefined;
    if (!spanContext.spanId || /^0+$/.test(spanContext.spanId)) return undefined;
    const sampled = (spanContext.traceFlags & TraceFlags.SAMPLED) === TraceFlags.SAMPLED;
    const tracestate = spanContext.traceState?.serialize();
    return {
      traceparent: `00-${spanContext.traceId}-${spanContext.spanId}-${sampled ? "01" : "00"}`,
      tracestate: tracestate || undefined,
    };
  };
  (globalThis as Record<string, unknown>)[ACTIVE_TRACEPARENT] = read;
}

function installMemoryGauges(): void {
  const meter = metrics.getMeter("premiergamedayhq-web");
  const rss = meter.createObservableGauge("process.runtime.nodejs.memory.rss", {
    description: "Resident set size of the Node process",
    unit: "By",
  });
  const heapUsed = meter.createObservableGauge("process.runtime.nodejs.memory.heap.used", {
    description: "V8 heap used",
    unit: "By",
  });
  const heapTotal = meter.createObservableGauge("process.runtime.nodejs.memory.heap.total", {
    description: "V8 heap total",
    unit: "By",
  });
  const external = meter.createObservableGauge("process.runtime.nodejs.memory.external", {
    description: "Node external memory",
    unit: "By",
  });
  const arrayBuffers = meter.createObservableGauge("process.runtime.nodejs.memory.array_buffers", {
    description: "ArrayBuffer and Buffer memory included in external",
    unit: "By",
  });
  meter.addBatchObservableCallback((result) => {
    const memory = process.memoryUsage();
    result.observe(rss, memory.rss);
    result.observe(heapUsed, memory.heapUsed);
    result.observe(heapTotal, memory.heapTotal);
    result.observe(external, memory.external);
    result.observe(arrayBuffers, memory.arrayBuffers);
  }, [rss, heapUsed, heapTotal, external, arrayBuffers]);

  const usage = meter.createObservableGauge("process.cgroup.memory.usage", {
    description: "cgroup memory.current",
    unit: "By",
  });
  usage.addCallback((result) => {
    const value = cgroupUsageBytes();
    if (value !== undefined) result.observe(value);
  });
  const limit = meter.createObservableGauge("process.cgroup.memory.limit", {
    description: "cgroup memory.max",
    unit: "By",
  });
  limit.addCallback((result) => {
    const value = cgroupLimitBytes();
    if (value !== undefined) result.observe(value);
  });

  const cpu = meter.createObservableGauge("process.cgroup.cpu.usage", {
    description: "Cumulative cgroup CPU time from cpu.stat usage_usec",
    unit: "s",
  });
  cpu.addCallback((result) => {
    const value = cgroupCpuUsageSeconds();
    if (value !== undefined) result.observe(value);
  });
}

/** Counts every HTTP request by route. Trace sampling does not drop this counter. */
function installHttpRouteCounter(): void {
  const meter = metrics.getMeter("premiergamedayhq-web");
  const requests = meter.createCounter("http.server.request.count", {
    description: "HTTP requests handled by the Next.js server",
  });
  setHttpRequestRecorder((sample) => {
    const attributes = httpServerMetricAttributes(sample);
    if (!attributes) return;
    requests.add(1, attributes);
  });
}

/** Starts traces and process memory and cgroup CPU export. The caller has already checked the endpoint. */
export function startNodeTelemetry(): void {
  if (started) return;
  started = true;

  let runtime: RuntimeNodeInstrumentation | undefined;
  try {
    runtime = new RuntimeNodeInstrumentation();
  } catch {
    runtime = undefined;
  }

  const httpAttributes = createAllowListAttributesProcessor(HTTP_METRIC_ATTRIBUTES);
  const configuration: Configuration = {
    serviceName: process.env.OTEL_SERVICE_NAME?.trim() || "premiergamedayhq-web",
    propagators: ["tracecontext"],
    instrumentations: runtime ? ["fetch", runtime] : ["fetch"],
    instrumentationConfig: {
      fetch: {
        propagateContextUrls: apiPropagateUrls(),
      },
    },
    spanProcessors: [
      "auto",
      {
        onStart(span) {
          redactSpan(span);
        },
        onEnd() {},
        shutdown() {
          return Promise.resolve();
        },
        forceFlush() {
          return Promise.resolve();
        },
      },
    ],
    metricReaders: [
      new PeriodicExportingMetricReader({
        exporter: new OTLPMetricExporter({
          temporalityPreference: AggregationTemporalityPreference.CUMULATIVE,
        }),
        exportIntervalMillis: 60_000,
      }),
    ],
    views: [
      { instrumentName: "http.server.*", attributesProcessors: [httpAttributes] },
      { instrumentName: "http.client.*", attributesProcessors: [httpAttributes] },
    ],
  };
  registerOTel(configuration);
  publishActiveTraceparent();
  installMemoryGauges();
  installHttpRouteCounter();
}
