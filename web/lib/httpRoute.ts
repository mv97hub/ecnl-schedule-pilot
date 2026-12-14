import { upstreamRoute } from "./upstreamRoute";

const METHODS = new Set(["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]);

/** Paths with no dynamic segment. Checked before the patterns below. */
const STATIC_ROUTES = new Set([
  "/",
  "/admin",
  "/admin/contributions",
  "/admin/field-gaps",
  "/admin/field-pins",
  "/admin/flags",
  "/admin/history",
  "/admin/terms",
  "/admin/users",
  "/api/auth/account",
  "/api/auth/apple",
  "/api/auth/apple/callback",
  "/api/auth/google",
  "/api/auth/google/callback",
  "/api/auth/logout",
  "/api/auth/me",
  "/api/og/away-day",
  "/api/og/h2h",
  "/app-icon.png",
  "/clubs",
  "/favicon.ico",
  "/file.svg",
  "/globe.svg",
  "/head-to-head",
  "/locations",
  "/locations/tip",
  "/locations/v2",
  "/locations/v3",
  "/next.svg",
  "/privacy",
  "/profile",
  "/profile/address",
  "/profile/calendar",
  "/profile/favorites",
  "/projected",
  "/standings",
  "/support",
  "/terms",
  "/vercel.svg",
  "/window.svg",
]);

type Segment = string | null;

/** `null` matches one path segment and is never copied into the route label. */
const DYNAMIC_ROUTES: ReadonlyArray<{ parts: readonly Segment[]; route: string }> = [
  { parts: ["admin", "contributions", null, null, "history"], route: "/admin/contributions/[kind]/[id]/history" },
  { parts: ["admin", "contributions", null, null], route: "/admin/contributions/[kind]/[id]" },
  { parts: ["admin", "flags", null], route: "/admin/flags/[id]" },
  { parts: ["admin", "issues", null], route: "/admin/issues/[id]" },
  { parts: ["admin", "terms", null], route: "/admin/terms/[id]" },
  { parts: ["clubs", null], route: "/clubs/[id]" },
  { parts: ["locations", "v2", null, "tip"], route: "/locations/v2/[venueKey]/tip" },
  { parts: ["locations", "v3", null, "tip"], route: "/locations/v3/[venueKey]/tip" },
  { parts: ["locations", "v2", null], route: "/locations/v2/[venueKey]" },
  { parts: ["locations", "v3", null], route: "/locations/v3/[venueKey]" },
  { parts: ["locations", null, "tip"], route: "/locations/[venueKey]/tip" },
  { parts: ["locations", null], route: "/locations/[venueKey]" },
  { parts: ["logos", null], route: "/logos/[club_id]" },
];

export type HttpRouteLabel = {
  method: string;
  route: string;
  upstreamRoute: string | null;
};

export type HttpRequestSample = HttpRouteLabel & {
  statusCode: number;
};

function methodLabel(method: string | undefined): string {
  const normalized = (method ?? "GET").toUpperCase();
  return METHODS.has(normalized) ? normalized : "OTHER";
}

/** Path only. A query, a hash, or an encoded `?` is dropped before any label is built. */
function requestPath(url: string): string | null {
  const raw = url.split(/[?#]/, 1)[0] ?? "";
  if (!raw.startsWith("/")) return null;
  let decoded: string;
  try {
    decoded = decodeURIComponent(raw);
  } catch {
    return null;
  }
  if (!decoded.startsWith("/") || decoded.includes("?") || decoded.includes("#") || decoded.includes("\\")) return null;
  if (decoded.length > 1 && decoded.endsWith("/")) decoded = decoded.slice(0, -1);
  return decoded;
}

function matchDynamic(parts: readonly string[]): string | null {
  for (const pattern of DYNAMIC_ROUTES) {
    if (pattern.parts.length !== parts.length) continue;
    let matched = true;
    for (let index = 0; index < parts.length; index += 1) {
      const expected = pattern.parts[index];
      if (expected !== null && expected !== parts[index]) {
        matched = false;
        break;
      }
    }
    if (matched) return pattern.route;
  }
  return null;
}

/** Low-cardinality route for metrics and the RSS log. Never the raw path or the query. */
export function labelHttpRequest(method: string | undefined, url: string | undefined): HttpRouteLabel {
  const httpMethod = methodLabel(method);
  const path = url ? requestPath(url) : null;
  if (!path) return { method: httpMethod, route: "unknown", upstreamRoute: null };
  const parts = path.split("/").filter((part) => part.length > 0);
  if (parts[0] === "_next") {
    if (parts[1] === "static") return { method: httpMethod, route: "/_next/static", upstreamRoute: null };
    if (parts[1] === "image") return { method: httpMethod, route: "/_next/image", upstreamRoute: null };
    return { method: httpMethod, route: "/_next", upstreamRoute: null };
  }
  if (parts[0] === "backend") {
    return {
      method: httpMethod,
      route: "/backend/[...path]",
      upstreamRoute: upstreamRoute(parts.slice(1)),
    };
  }
  if (STATIC_ROUTES.has(path)) return { method: httpMethod, route: path, upstreamRoute: null };
  const dynamic = matchDynamic(parts);
  if (dynamic) return { method: httpMethod, route: dynamic, upstreamRoute: null };
  return { method: httpMethod, route: "other", upstreamRoute: null };
}

/** Attributes kept by the http.server.* allow list. Query strings are not attributes. */
export function httpServerMetricAttributes(sample: HttpRequestSample): Record<string, string | number> | null {
  if (!sample.route || sample.route.includes("?") || sample.route.includes("#") || sample.route.includes(" ")) return null;
  const attributes: Record<string, string | number> = {
    "http.request.method": sample.method,
    "http.route": sample.route,
  };
  if (Number.isInteger(sample.statusCode) && sample.statusCode >= 100 && sample.statusCode <= 599) {
    attributes["http.response.status_code"] = sample.statusCode;
  }
  if (sample.upstreamRoute && !sample.upstreamRoute.includes("?") && !sample.upstreamRoute.includes("#")) {
    attributes["upstream.route"] = sample.upstreamRoute;
  }
  return attributes;
}
