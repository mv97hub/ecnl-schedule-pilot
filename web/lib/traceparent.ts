/**
 * TraceIdRatioBased.get_bound_for_rate(0.05) on SDK 1.46.1.
 * Python's round(0.05 * 2**64) in IEEE-754. Do not recompute this with a JavaScript Number.
 */
export const RATE_BOUND = BigInt("922337203685477632");

/** Browser calls to the API send traceparent. The API CORS middleware echoes it for an allowed origin. */
export const BROWSER_API_TRACEPARENT = true;

export const ACTIVE_TRACEPARENT = "__pghActiveTraceparent";

const TRACEPARENT_PATTERN = /^00-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}$/i;

export type TraceTarget = "api" | "site";

type ContinuedTrace = {
  traceparent: string;
  tracestate?: string;
};

type ActiveTraceparent = () => ContinuedTrace | undefined;

function bytesToHex(bytes: Uint8Array): string {
  let hex = "";
  for (const byte of bytes) hex += byte.toString(16).padStart(2, "0");
  return hex;
}

/** Sampled when the low 64 bits of the trace id are strictly below RATE_BOUND. */
export function sampledFlag(traceId: Uint8Array): "00" | "01" {
  let hex = "";
  for (let index = 8; index < 16; index += 1) hex += (traceId[index] ?? 0).toString(16).padStart(2, "0");
  return BigInt(`0x${hex}`) < RATE_BOUND ? "01" : "00";
}

export function traceparent(): string {
  const trace = crypto.getRandomValues(new Uint8Array(16));
  const span = crypto.getRandomValues(new Uint8Array(8));
  return `00-${bytesToHex(trace)}-${bytesToHex(span)}-${sampledFlag(trace)}`;
}

export function shouldSendTraceparent(target: TraceTarget, browser = typeof window !== "undefined"): boolean {
  if (!browser) return true;
  if (target === "site") return true;
  return BROWSER_API_TRACEPARENT;
}

function continuedTrace(): ContinuedTrace | undefined {
  if (typeof window !== "undefined") return undefined;
  const reader = (globalThis as Record<string, unknown>)[ACTIVE_TRACEPARENT];
  if (typeof reader !== "function") return undefined;
  const header = (reader as ActiveTraceparent)();
  if (!header || !TRACEPARENT_PATTERN.test(header.traceparent)) return undefined;
  return header;
}

/** Sets traceparent. Drops baggage. Keeps every other header the caller already set. */
export function traceHeaders(existing: HeadersInit | undefined, target: TraceTarget, browser = typeof window !== "undefined"): Headers {
  const headers = new Headers(existing);
  headers.delete("baggage");
  if (!shouldSendTraceparent(target, browser)) return headers;
  if (headers.has("traceparent")) return headers;
  const continued = browser ? undefined : continuedTrace();
  if (continued) {
    headers.set("traceparent", continued.traceparent);
    if (continued.tracestate) headers.set("tracestate", continued.tracestate);
    return headers;
  }
  headers.set("traceparent", traceparent());
  return headers;
}
