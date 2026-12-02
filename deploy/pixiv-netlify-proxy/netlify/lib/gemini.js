const CORS = {
  "access-control-allow-origin": "*",
  "access-control-allow-methods": "GET, POST, DELETE, OPTIONS",
  "access-control-allow-headers": "authorization, content-type, x-goog-api-key, x-goog-api-client",
  "cache-control": "no-store",
};
const METHODS = new Set(["GET", "POST", "DELETE"]);
const REQUEST_HEADERS = ["accept", "authorization", "content-type", "x-goog-api-key", "x-goog-api-client"];
const RESPONSE_HEADERS = ["content-type", "retry-after"];

export function isGeminiPath(path) {
  return /^\/v1(?:beta|alpha)?\//.test(path);
}

function errorResponse(status, message) {
  return Response.json({ error: { message } }, { status, headers: CORS });
}

export async function handleGemini(request, fetcher = fetch) {
  if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: CORS });
  if (!METHODS.has(request.method)) return errorResponse(405, "Unsupported Gemini method");

  const incoming = new URL(request.url);
  const upstream = new URL("https://generativelanguage.googleapis.com");
  upstream.pathname = incoming.pathname;
  incoming.searchParams.delete("_path");
  upstream.search = incoming.searchParams.toString();

  const headers = new Headers();
  for (const name of REQUEST_HEADERS) {
    if (request.headers.has(name)) headers.set(name, request.headers.get(name));
  }
  headers.set("accept-encoding", "identity");
  if (!headers.get("x-goog-api-key") && !headers.get("authorization") && !upstream.searchParams.get("key")) {
    return errorResponse(401, "Supply your own Gemini API credentials");
  }

  try {
    const response = await fetcher(upstream, {
      method: request.method,
      headers,
      body: request.body,
      duplex: "half",
      redirect: "manual",
    });
    if (response.status >= 300 && response.status < 400 && response.status !== 304) {
      await response.body?.cancel();
      return errorResponse(502, "Unexpected Gemini upstream redirect");
    }
    const outgoing = new Headers(CORS);
    for (const name of RESPONSE_HEADERS) {
      if (response.headers.has(name)) outgoing.set(name, response.headers.get(name));
    }
    return new Response(response.body, { status: response.status, headers: outgoing });
  } catch {
    return errorResponse(502, "Could not reach Gemini upstream");
  }
}
