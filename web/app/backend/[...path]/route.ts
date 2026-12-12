import { context, propagation, SpanStatusCode, trace, type TextMapGetter } from "@opentelemetry/api";
import { connection, type NextRequest } from "next/server";

import { upstreamAuthorization } from "@/lib/proxyAuth";
import { forwardedRequestHeaders, proxyUpstream } from "@/lib/proxyTrace";
import { SESSION_COOKIE } from "@/lib/siteAuth";
import { upstreamRoute } from "@/lib/upstreamRoute";

const TRACE_HEADERS: TextMapGetter<Headers> = {
  get(headers, key) {
    const value = headers.get(key);
    return value === null ? undefined : value;
  },
  keys(headers) {
    return ["traceparent", "tracestate"].filter((key) => headers.has(key));
  },
};
const TEAM_LIST_TTL_MS = 60_000;

type TeamListEntry = { status: number; contentType: string | null; body: Uint8Array };

const teamLists = new Map<string, { at: number; pending: Promise<TeamListEntry> }>();

/** Full `GET /teams` catalogs only. `?ids=` stays uncached because those keys vary per page. */
function teamCatalogKey(path: string[], search: string): string | null {
  if (path.length !== 1 || path[0] !== "teams") return null;
  const params = new URLSearchParams(search);
  if (params.has("ids")) return null;
  params.sort();
  return params.toString();
}

function teamListResponse(entry: TeamListEntry): Response {
  const responseHeaders = new Headers();
  if (entry.contentType) responseHeaders.set("content-type", entry.contentType);
  responseHeaders.set("cache-control", "private, no-store");
  return new Response(entry.body.slice(), { status: entry.status, headers: responseHeaders });
}

async function loadTeamList(target: URL, headers: Headers): Promise<{ store: boolean; entry: TeamListEntry }> {
  const upstream = await fetch(target, {
    method: "GET",
    headers,
    redirect: "manual",
    cache: "no-store",
    signal: AbortSignal.timeout(30_000),
  });
  return {
    store: upstream.ok,
    entry: {
      status: upstream.status,
      contentType: upstream.headers.get("content-type"),
      body: new Uint8Array(await upstream.arrayBuffer()),
    },
  };
}

function sharedTeamList(key: string, target: URL, headers: Headers): Promise<TeamListEntry> {
  const now = Date.now();
  const hit = teamLists.get(key);
  if (hit && now - hit.at < TEAM_LIST_TTL_MS) return hit.pending;
  const slot: { pending: Promise<TeamListEntry> | null } = { pending: null };
  const pending = loadTeamList(target, headers)
    .then((result) => {
      if (!result.store && teamLists.get(key)?.pending === slot.pending) teamLists.delete(key);
      return result.entry;
    })
    .catch((error: unknown) => {
      if (teamLists.get(key)?.pending === slot.pending) teamLists.delete(key);
      throw error;
    });
  slot.pending = pending;
  teamLists.delete(key);
  teamLists.set(key, { at: now, pending });
  if (teamLists.size > 8) {
    const oldest = teamLists.keys().next().value;
    if (oldest !== undefined && oldest !== key) teamLists.delete(oldest);
  }
  return pending;
}

/**
 * Same origin the website uses. Read after `connection()` so a Render
 * runtime value is not frozen into a prerendered response.
 */
async function apiOrigin(): Promise<string> {
  await connection();
  const configured = process.env.NEXT_PUBLIC_API_URL?.trim();
  return (configured || "http://127.0.0.1:8000").replace(/\/$/, "");
}

function upstreamUrl(origin: string, path: string[], search: string): URL | null {
  if (path.length === 0) return null;
  for (const segment of path) {
    if (!segment || segment === "." || segment === ".." || segment.includes("/") || segment.includes("\\")) {
      return null;
    }
  }
  const url = new URL(origin);
  const prefix = url.pathname.replace(/\/$/, "");
  url.pathname = `${prefix}/${path.map((segment) => encodeURIComponent(segment)).join("/")}`;
  url.search = search;
  return url;
}

async function inProxySpan(request: NextRequest, routeName: string, run: () => Promise<Response>): Promise<Response> {
  const parent = propagation.extract(context.active(), request.headers, TRACE_HEADERS);
  return context.with(parent, () =>
    trace.getTracer("premiergamedayhq-web").startActiveSpan("backend", async (span) => {
      span.setAttribute("upstream.route", routeName);
      try {
        const response = await run();
        span.setAttribute("http.response.status_code", response.status);
        if (response.status >= 500) span.setStatus({ code: SpanStatusCode.ERROR });
        return response;
      } catch (error) {
        span.setStatus({ code: SpanStatusCode.ERROR });
        throw error;
      } finally {
        span.end();
      }
    }),
  );
}

async function proxy(request: NextRequest, contextParams: { params: Promise<{ path: string[] }> }): Promise<Response> {
  const { path } = await contextParams.params;
  return inProxySpan(request, upstreamRoute(path), async () => {
    const target = upstreamUrl(await apiOrigin(), path, request.nextUrl.search);
    if (!target) {
      return Response.json({ detail: "Invalid path" }, { status: 400 });
    }

    const headers = forwardedRequestHeaders((name) => request.headers.get(name));
    const authorization = upstreamAuthorization(
      request.cookies.get(SESSION_COOKIE)?.value,
      request.headers.get("authorization"),
    );
    if (authorization) headers.set("authorization", authorization);

    const method = request.method.toUpperCase();
    const catalogKey = method === "GET" ? teamCatalogKey(path, request.nextUrl.search) : null;
    if (catalogKey !== null) {
      try {
        return teamListResponse(await sharedTeamList(catalogKey, target, headers));
      } catch {
        return Response.json({ detail: "API unavailable" }, { status: 502 });
      }
    }

    const hasBody = method !== "GET" && method !== "HEAD";
    return proxyUpstream({
      target,
      method,
      headers,
      body: hasBody ? await request.arrayBuffer() : undefined,
      signal: request.signal,
    });
  });
}

export const GET = proxy;
export const HEAD = proxy;
export const POST = proxy;
export const PUT = proxy;
export const PATCH = proxy;
export const DELETE = proxy;
