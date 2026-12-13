/**
 * Next.js calls register() on every runtime. Export only from the Node
 * server, and only when an OTLP endpoint is set. An empty endpoint must
 * not fall through to http://localhost:4318.
 */
export function shouldExportTelemetry(env: NodeJS.ProcessEnv = process.env): boolean {
  return env.NEXT_RUNTIME === "nodejs" && Boolean(env.OTEL_EXPORTER_OTLP_ENDPOINT?.trim());
}

export async function register(): Promise<void> {
  if (process.env.NEXT_RUNTIME === "nodejs") {
    if (!process.env.OTEL_EXPORTER_OTLP_ENDPOINT?.trim()) return;
    const { startNodeTelemetry } = await import("./lib/nodeTelemetry");
    startNodeTelemetry();
  }
}
