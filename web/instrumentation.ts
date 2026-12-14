/**
 * Next.js calls register() on every runtime. The production RSS dump is
 * installed on the Node server. Traces and metrics export only when an OTLP
 * endpoint is set, so an empty endpoint cannot fall through to localhost:4318.
 */
export function shouldExportTelemetry(env: NodeJS.ProcessEnv = process.env): boolean {
  return env.NEXT_RUNTIME === "nodejs" && Boolean(env.OTEL_EXPORTER_OTLP_ENDPOINT?.trim());
}

export async function register(): Promise<void> {
  if (process.env.NEXT_RUNTIME !== "nodejs") return;
  const { installProductionRequestHook } = await import("./lib/requestHook");
  installProductionRequestHook();
  if (!process.env.OTEL_EXPORTER_OTLP_ENDPOINT?.trim()) return;
  const { startNodeTelemetry } = await import("./lib/nodeTelemetry");
  startNodeTelemetry();
}
