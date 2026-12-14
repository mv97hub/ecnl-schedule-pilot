import assert from "node:assert/strict";
import { createServer, Server } from "node:http";
import { register } from "node:module";
import { describe, test } from "node:test";

import type { HttpRequestSample } from "./httpRoute.ts";

// Next typechecks extensionless imports. Node still needs the .ts file.
register("data:text/javascript," + encodeURIComponent(`
export async function resolve(specifier, context, nextResolve) {
  if ((specifier.startsWith("./") || specifier.startsWith("../")) && !/\\.[cm]?[jt]s$/.test(specifier)) {
    return nextResolve(specifier + ".ts", context);
  }
  return nextResolve(specifier, context);
}
`));

const { installProductionRequestHook, setHttpRequestRecorder } = await import("./requestHook.ts");
const { recentRoutesSnapshot, resetRecentRoutes } = await import("./rssDump.ts");

describe("request hook", { concurrency: false }, () => {
  test("the request hook stays off outside production", () => {
    const emit = Server.prototype.emit;
    installProductionRequestHook();
    assert.equal(Server.prototype.emit, emit);
  });

  test("a finished request records the route template and drops the query", async () => {
    const previousEnv = process.env.NODE_ENV;
    const previousRuntime = process.env.NEXT_RUNTIME;
    const emit = Server.prototype.emit;
    process.env.NODE_ENV = "production";
    process.env.NEXT_RUNTIME = "nodejs";
    const seen: HttpRequestSample[] = [];
    const server = createServer((_req, res) => {
      res.writeHead(204);
      res.end();
    });
    resetRecentRoutes();
    try {
      setHttpRequestRecorder((sample) => {
        seen.push(sample);
      });
      installProductionRequestHook();
      await new Promise<void>((resolve, reject) => {
        server.once("error", reject);
        server.listen(0, "127.0.0.1", () => resolve());
      });
      const address = server.address();
      if (!address || typeof address === "string") throw new Error("no port");
      const response = await fetch(`http://127.0.0.1:${address.port}/backend/teams/15/schedule?token=secret`);
      assert.equal(response.status, 204);
      assert.equal(seen.length, 1);
      assert.equal(seen[0]?.method, "GET");
      assert.equal(seen[0]?.route, "/backend/[...path]");
      assert.equal(seen[0]?.upstreamRoute, "/teams/{team_id}/schedule");
      assert.equal(seen[0]?.statusCode, 204);
      const encoded = JSON.stringify(seen);
      assert.equal(encoded.includes("secret"), false);
      assert.equal(encoded.includes("15"), false);
      assert.deepEqual(recentRoutesSnapshot(), ["/backend/[...path]"]);
      assert.equal(JSON.stringify(recentRoutesSnapshot()).includes("secret"), false);
      assert.equal(JSON.stringify(recentRoutesSnapshot()).includes("15"), false);
    } finally {
      resetRecentRoutes();
      setHttpRequestRecorder(undefined);
      Server.prototype.emit = emit;
      if (previousEnv === undefined) delete process.env.NODE_ENV;
      else process.env.NODE_ENV = previousEnv;
      if (previousRuntime === undefined) delete process.env.NEXT_RUNTIME;
      else process.env.NEXT_RUNTIME = previousRuntime;
      if (server.listening) {
        await new Promise<void>((resolve) => {
          server.close(() => resolve());
        });
      }
    }
  });
});
