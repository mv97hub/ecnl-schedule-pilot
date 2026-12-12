import { type NextRequest } from "next/server";

import {
  fieldGapsHref,
  fieldGapsPage,
  gapPageNumber,
  MAX_GAPS_BYTES,
  parseFieldGapsBody,
  takeLimitedBytes,
  type FieldGaps,
  type GapPage,
  type GapPages,
} from "@/lib/adminFieldGaps";
import { apiOrigin, htmlResponse, openAdmin, redirectTo } from "@/lib/adminInbox";

function emptyPage<T>(): GapPage<T> {
  return { total: 0, page: 1, rows: [] };
}

const EMPTY: FieldGaps = {
  blank_city_locations: emptyPage(),
  unpinned_complexes: emptyPage(),
  tbd_games: emptyPage(),
};

function savedCount(value: string | null): number | null {
  if (!value || !/^[1-9]\d{0,6}$/.test(value)) return null;
  return Number(value);
}

function collapsed(value: FormDataEntryValue | null): string {
  return textValue(value).replace(/\s+/g, " ");
}

function textValue(value: FormDataEntryValue | null): string {
  return typeof value === "string" ? value.trim() : "";
}

function pagesFrom(blank: string | null, complexPage: string | null, tbd: string | null): GapPages {
  return {
    blank: gapPageNumber(blank),
    complex: gapPageNumber(complexPage),
    tbd: gapPageNumber(tbd),
  };
}

function coordinatePair(value: string): { latitude: string; longitude: string } | null {
  const text = value.replace(/\u00a0/g, " ").replace(/\u202f/g, " ").trim();
  const match = text.match(/^(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)$/);
  if (!match) return null;
  const latitude = Number(match[1]);
  const longitude = Number(match[2]);
  if (!Number.isFinite(latitude) || latitude < -90 || latitude > 90) return null;
  if (!Number.isFinite(longitude) || longitude < -180 || longitude > 180) return null;
  return { latitude: match[1], longitude: match[2] };
}

async function cancelBody(upstream: Response): Promise<void> {
  await upstream.body?.cancel().catch(() => undefined);
}

async function readGaps(upstream: Response): Promise<FieldGaps | null> {
  const declared = Number(upstream.headers.get("content-length") || "");
  if (Number.isFinite(declared) && declared > MAX_GAPS_BYTES) {
    await cancelBody(upstream);
    return null;
  }
  if (!upstream.body) return null;
  const bytes = await takeLimitedBytes(upstream.body, MAX_GAPS_BYTES);
  if (!bytes) return null;
  return parseFieldGapsBody(bytes);
}

export async function GET(request: NextRequest): Promise<Response> {
  const notice = request.nextUrl.searchParams.get("notice");
  const updated = savedCount(request.nextUrl.searchParams.get("updated"));
  const pages = pagesFrom(
    request.nextUrl.searchParams.get("blank_page"),
    request.nextUrl.searchParams.get("complex_page"),
    request.nextUrl.searchParams.get("tbd_page"),
  );
  const here = request.nextUrl.pathname + request.nextUrl.search;
  const gate = await openAdmin(request, here);
  if (gate instanceof Response) return gate;

  const url = new URL(`${await apiOrigin()}/admin/field-gaps`);
  url.searchParams.set("blank_page", String(pages.blank));
  url.searchParams.set("complex_page", String(pages.complex));
  url.searchParams.set("tbd_page", String(pages.tbd));
  let upstream: Response;
  try {
    upstream = await fetch(url, {
      headers: { accept: "application/json", authorization: `Bearer ${gate.token}` },
      cache: "no-store",
    });
  } catch {
    return htmlResponse(fieldGapsPage(EMPTY, true, notice, pages, updated));
  }
  if (upstream.status === 401) {
    await cancelBody(upstream);
    return redirectTo(`/profile?next=${encodeURIComponent(here)}`, [], request);
  }
  if (upstream.status === 403) {
    await cancelBody(upstream);
    return redirectTo("/", [], request);
  }
  if (!upstream.ok) {
    await cancelBody(upstream);
    return htmlResponse(fieldGapsPage(EMPTY, true, notice, pages, updated));
  }
  const gaps = await readGaps(upstream);
  if (!gaps) return htmlResponse(fieldGapsPage(EMPTY, true, notice, pages, updated));
  return htmlResponse(fieldGapsPage(gaps, false, notice, pages, updated));
}

async function saveCity(request: NextRequest, form: FormData, pages: GapPages, token: string): Promise<Response> {
  const here = fieldGapsHref(pages, null, "blank-city");
  const city = collapsed(form.get("city"));
  const state = collapsed(form.get("state"));
  if (!city && !state) return redirectTo(fieldGapsHref(pages, "empty", "blank-city"), [], request);
  if (city.length > 80) return redirectTo(fieldGapsHref(pages, "citylen", "blank-city"), [], request);
  if (state && !/^[A-Za-z]{2}$/.test(state)) return redirectTo(fieldGapsHref(pages, "state", "blank-city"), [], request);

  let upstream: Response;
  try {
    upstream = await fetch(`${await apiOrigin()}/admin/field-gaps`, {
      method: "POST",
      headers: { accept: "application/json", authorization: `Bearer ${token}`, "content-type": "application/json" },
      body: JSON.stringify({ location: collapsed(form.get("location")), city, state }),
      cache: "no-store",
    });
  } catch {
    return redirectTo(fieldGapsHref(pages, "error", "blank-city"), [], request);
  }
  if (upstream.status === 401) {
    await cancelBody(upstream);
    return redirectTo(`/profile?next=${encodeURIComponent(here)}`, [], request);
  }
  if (upstream.status === 403) {
    await cancelBody(upstream);
    return redirectTo("/", [], request);
  }
  if (!upstream.ok) {
    await cancelBody(upstream);
    return redirectTo(fieldGapsHref(pages, "error", "blank-city"), [], request);
  }
  let updated = 0;
  try {
    const body = (await upstream.json()) as { updated?: unknown };
    if (typeof body.updated === "number" && Number.isInteger(body.updated) && body.updated > 0) updated = body.updated;
  } catch {
    return redirectTo(fieldGapsHref(pages, "error", "blank-city"), [], request);
  }
  if (!updated) return redirectTo(fieldGapsHref(pages, "missing", "blank-city"), [], request);
  return redirectTo(fieldGapsHref(pages, "saved", "blank-city", updated), [], request);
}

export async function POST(request: NextRequest): Promise<Response> {
  const form = await request.formData();
  const pages = pagesFrom(textValue(form.get("blank_page")) || null, textValue(form.get("complex_page")) || null, textValue(form.get("tbd_page")) || null);
  const here = fieldGapsHref(pages);
  const gate = await openAdmin(request, here);
  if (gate instanceof Response) return gate;
  const action = textValue(form.get("action"));
  if (action === "city") return saveCity(request, form, pages, gate.token);
  if (action !== "manual") return redirectTo(fieldGapsHref(pages, "error"), [], request);

  const pair = coordinatePair(textValue(form.get("point")));
  const venueKey = textValue(form.get("venue_key"));
  if (!venueKey || !pair) return redirectTo(fieldGapsHref(pages, "coords"), [], request);

  let upstream: Response;
  try {
    upstream = await fetch(`${await apiOrigin()}/admin/field-pins`, {
      method: "POST",
      headers: { accept: "application/json", authorization: `Bearer ${gate.token}`, "content-type": "application/json" },
      body: JSON.stringify({
        venue_key: venueKey,
        latitude: pair.latitude,
        longitude: pair.longitude,
        venue_name: textValue(form.get("venue_name")).slice(0, 160) || null,
        city: textValue(form.get("city")).slice(0, 80) || null,
        state: textValue(form.get("state")).slice(0, 2) || null,
      }),
      cache: "no-store",
    });
  } catch {
    return redirectTo(fieldGapsHref(pages, "error"), [], request);
  }
  if (upstream.status === 401) {
    await cancelBody(upstream);
    return redirectTo(`/profile?next=${encodeURIComponent(here)}`, [], request);
  }
  if (upstream.status === 403) {
    await cancelBody(upstream);
    return redirectTo("/", [], request);
  }
  if (!upstream.ok) {
    await cancelBody(upstream);
    return redirectTo(fieldGapsHref(pages, "error"), [], request);
  }
  await cancelBody(upstream);
  return redirectTo(fieldGapsHref(pages, "manual"), [], request);
}
