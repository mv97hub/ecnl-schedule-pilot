import { type NextRequest } from "next/server";

import { fieldGapsPage, readFieldGaps, type FieldGaps } from "@/lib/adminFieldGaps";
import { apiOrigin, htmlResponse, openAdmin, redirectTo } from "@/lib/adminInbox";

const EMPTY: FieldGaps = { blank_city_games: [], unpinned_complexes: [], tbd_games: [] };

export async function GET(request: NextRequest): Promise<Response> {
  const here = "/admin/field-gaps";
  const gate = await openAdmin(request, here);
  if (gate instanceof Response) return gate;

  let upstream: Response;
  try {
    upstream = await fetch(`${await apiOrigin()}/admin/field-gaps`, {
      headers: { accept: "application/json", authorization: `Bearer ${gate.token}` },
      cache: "no-store",
    });
  } catch {
    return htmlResponse(fieldGapsPage(EMPTY, true));
  }
  if (upstream.status === 401) return redirectTo(`/profile?next=${encodeURIComponent(here)}`, [], request);
  if (upstream.status === 403) return redirectTo("/", [], request);
  if (!upstream.ok) return htmlResponse(fieldGapsPage(EMPTY, true));
  let payload: unknown;
  try {
    payload = await upstream.json();
  } catch {
    return htmlResponse(fieldGapsPage(EMPTY, true));
  }
  const gaps = readFieldGaps(payload);
  if (!gaps) return htmlResponse(fieldGapsPage(EMPTY, true));
  return htmlResponse(fieldGapsPage(gaps, false));
}
