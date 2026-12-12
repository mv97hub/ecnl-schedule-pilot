/**
 * TraceIdRatioBased.get_bound_for_rate(0.05) on SDK 1.46.1.
 * Python's round(0.05 * 2**64) in IEEE-754. Do not recompute this with a JavaScript Number.
 */
export const RATE_BOUND = BigInt("922337203685477632");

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

async function randomBytes(length: number): Promise<Uint8Array> {
  const webCrypto = globalThis.crypto;
  if (webCrypto && typeof webCrypto.getRandomValues === "function") {
    return webCrypto.getRandomValues(new Uint8Array(length));
  }
  const expoCrypto = await import("expo-crypto");
  return expoCrypto.getRandomBytesAsync(length);
}

/** A root W3C traceparent. An unsampled header is still returned. */
export async function traceparent(): Promise<string> {
  const trace = await randomBytes(16);
  const span = await randomBytes(8);
  return `00-${bytesToHex(trace)}-${bytesToHex(span)}-${sampledFlag(trace)}`;
}
