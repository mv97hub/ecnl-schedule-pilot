/** Headers copied to the API. Baggage is intentionally absent. */
export const FORWARDED_REQUEST_HEADERS = [
  "accept",
  "content-type",
  "x-profile-key",
  "x-forwarded-for",
  "traceparent",
  "tracestate",
] as const;

export function forwardedRequestHeaders(get: (name: string) => string | null): Headers {
  const headers = new Headers();
  for (const name of FORWARDED_REQUEST_HEADERS) {
    const value = get(name);
    if (value) headers.set(name, value);
  }
  return headers;
}

export async function proxyUpstream(input: {
  target: URL;
  method: string;
  headers: Headers;
  body?: ArrayBuffer;
  signal?: AbortSignal;
  fetchImpl?: typeof fetch;
}): Promise<Response> {
  const method = input.method.toUpperCase();
  const hasBody = method !== "GET" && method !== "HEAD";
  let upstream: Response;
  try {
    upstream = await (input.fetchImpl ?? fetch)(input.target, {
      method,
      headers: input.headers,
      body: hasBody ? input.body : undefined,
      redirect: "manual",
      cache: "no-store",
      signal: input.signal,
    });
  } catch {
    return Response.json({ detail: "API unavailable" }, { status: 502 });
  }

  const responseHeaders = new Headers();
  const contentType = upstream.headers.get("content-type");
  if (contentType) responseHeaders.set("content-type", contentType);
  const location = upstream.headers.get("location");
  if (location) responseHeaders.set("location", location);
  responseHeaders.set("cache-control", "private, no-store");
  return new Response(upstream.body, {
    status: upstream.status,
    headers: responseHeaders,
  });
}
