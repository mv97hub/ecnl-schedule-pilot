import { Server, type IncomingMessage, type ServerResponse } from "node:http";

import { labelHttpRequest, type HttpRequestSample } from "./httpRoute";
import { dumpRss, rememberRoute } from "./rssDump";

type Emit = (this: Server, event: string | symbol, ...args: unknown[]) => boolean;

let installed = false;
let recordSample: ((sample: HttpRequestSample) => void) | undefined;

export function setHttpRequestRecorder(recorder: ((sample: HttpRequestSample) => void) | undefined): void {
  recordSample = recorder;
}

function finishSample(res: ServerResponse, sample: HttpRequestSample): void {
  let recorded = false;
  const record = () => {
    if (recorded) return;
    recorded = true;
    try {
      dumpRss(sample.route);
    } catch {
      // A memory sample must not fail the response.
    }
    try {
      recordSample?.({ ...sample, statusCode: res.statusCode });
    } catch {
      // A metric must not fail the response.
    }
  };
  res.on("finish", record);
  res.on("close", record);
}

/**
 * `next start` accepts on `http.Server`. Patching `emit` sees every request,
 * including the ones the trace sampler does not record.
 */
export function installProductionRequestHook(): void {
  if (installed) return;
  if (process.env.NODE_ENV !== "production" || process.env.NEXT_RUNTIME !== "nodejs") return;
  installed = true;
  const original = Server.prototype.emit as unknown as Emit;
  Server.prototype.emit = function (this: Server, event: string | symbol, ...args: unknown[]): boolean {
    if (event !== "request") return original.call(this, event, ...args);
    const req = args[0] as IncomingMessage | undefined;
    const res = args[1] as ServerResponse | undefined;
    const sample = labelHttpRequest(req?.method, req?.url);
    try {
      rememberRoute(sample.route);
      dumpRss(sample.route);
    } catch {
      // A memory sample must not fail the request.
    }
    if (res && typeof res.on === "function") finishSample(res, { ...sample, statusCode: res.statusCode });
    return original.call(this, event, ...args);
  } as typeof Server.prototype.emit;
}
