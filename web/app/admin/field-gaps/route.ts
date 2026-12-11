import { type NextRequest } from "next/server";

import { fieldGapsPage, readFieldGaps, type FieldGaps } from "@/lib/adminFieldGaps";
import { apiOrigin, htmlResponse, openAdmin, redirectTo } from "@/lib/adminInbox";

const EMPTY: FieldGaps = { blank_city_games: [], unpinned_complexes: [], tbd_games: [] };
const HERE = "/admin/field-gaps";

function textValue(value: FormDataEntryValue | null): string {
  return typeof value === "string" ? value.trim() : "";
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

function noticeHref(notice: string): string {
  return notice ? `${HERE}?notice=${encodeURIComponent(notice)}` : HERE;
}

export async function GET(request: NextRequest): Promise<Response> {
  const notice = request.nextUrl.searchParams.get("notice");
  const gate = await openAdmin(request, HERE);
  if (gate instanceof Response) return gate;

  let upstream: Response;
  try {
    upstream = await fetch(`${await apiOrigin()}/admin/field-gaps`, {
      headers: { accept: "application/json", authorization: `Bearer ${gate.token}` },
      cache: "no-store",
    });
  } catch {
    return htmlResponse(fieldGapsPage(EMPTY, true, notice));
  }
  if (upstream.status === 401) return redirectTo(`/profile?next=${encodeURIComponent(HERE)}`, [], request);
  if (upstream.status === 403) return redirectTo("/", [], request);
  if (!upstream.ok) return htmlResponse(fieldGapsPage(EMPTY, true, notice));
  let payload: unknown;
  try {
    payload = await upstream.json();
  } catch {
    return htmlResponse(fieldGapsPage(EMPTY, true, notice));
  }
  const gaps = readFieldGaps(payload);
  if (!gaps) return htmlResponse(fieldGapsPage(EMPTY, true, notice));
  return htmlResponse(fieldGapsPage(gaps, false, notice));
}

export async function POST(request: NextRequest): Promise<Response> {
  const form = await request.formData();
  const gate = await openAdmin(request, HERE);
  if (gate instanceof Response) return gate;
  if (textValue(form.get("action")) !== "manual") return redirectTo(noticeHref("error"), [], request);

  const pair = coordinatePair(textValue(form.get("point")));
  const venueKey = textValue(form.get("venue_key"));
  if (!venueKey || !pair) return redirectTo(noticeHref("coords"), [], request);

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
    return redirectTo(noticeHref("error"), [], request);
  }
  if (upstream.status === 401) return redirectTo(`/profile?next=${encodeURIComponent(HERE)}`, [], request);
  if (upstream.status === 403) return redirectTo("/", [], request);
  if (!upstream.ok) return redirectTo(noticeHref("error"), [], request);
  return redirectTo(noticeHref("manual"), [], request);
}
