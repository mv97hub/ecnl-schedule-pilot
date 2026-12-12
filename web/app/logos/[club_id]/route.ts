import { connection } from "next/server";

/**
 * Public crest URL. Streams the stored file from the API and keeps its
 * cache header. This is not the /backend proxy, which marks every response
 * private and no-store.
 */
async function apiOrigin(): Promise<string> {
  await connection();
  const configured = process.env.NEXT_PUBLIC_API_URL?.trim();
  return (configured || "http://127.0.0.1:8000").replace(/\/$/, "");
}

export async function GET(request: Request, context: { params: Promise<{ club_id: string }> }): Promise<Response> {
  const { club_id } = await context.params;
  if (!/^[1-9]\d*$/.test(club_id)) {
    return new Response(null, { status: 404 });
  }

  let upstream: Response;
  try {
    upstream = await fetch(`${await apiOrigin()}/logos/${club_id}`, { cache: "no-store", signal: request.signal });
  } catch {
    return new Response(null, { status: 502 });
  }
  if (!upstream.ok || upstream.body == null) {
    return new Response(null, { status: upstream.status === 404 ? 404 : 502 });
  }

  const headers = new Headers();
  const contentType = upstream.headers.get("content-type");
  if (contentType) headers.set("content-type", contentType);
  const cacheControl = upstream.headers.get("cache-control");
  if (cacheControl) headers.set("cache-control", cacheControl);
  return new Response(upstream.body, { status: 200, headers });
}
