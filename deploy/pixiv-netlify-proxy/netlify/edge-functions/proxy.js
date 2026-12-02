// Netlify Edge Function，无第三方依赖。部署环境必须设置 PROXY_KEY。
const REQUEST_HEADERS = [
  "accept", "content-type", "authorization", "user-agent", "accept-language",
  "app-os", "app-os-version", "app-version", "x-client-time", "x-client-hash",
  "range", "if-none-match", "if-modified-since",
];
const RESPONSE_HEADERS = [
  "content-type", "content-range", "accept-ranges", "etag", "last-modified", "retry-after",
];

function json(status, message) {
  return Response.json({ message }, { status, headers: { "cache-control": "no-store" } });
}

export function resolveUpstream(pathname) {
  if (/^\/api\/v[12]\//.test(pathname)) {
    return { url: new URL(`https://app-api.pixiv.net${pathname.slice(4)}`), methods: ["GET"] };
  }
  if (pathname === "/auth/token") {
    return { url: new URL("https://oauth.secure.pixiv.net/auth/token"), methods: ["POST"] };
  }
  if (/^\/image\/(img-original|img-master|c|common|user-profile|profile-background)\//.test(pathname)) {
    return { url: new URL(`https://i.pximg.net${pathname.slice(6)}`), methods: ["GET", "HEAD"], image: true };
  }
  return null;
}

export async function handle(request, { key, fetcher = fetch } = {}) {
  const incoming = new URL(request.url);
  if (incoming.pathname === "/health" && request.method === "GET") {
    return Response.json({ ok: true, configured: Boolean(key), upstreamTested: false },
      { headers: { "cache-control": "no-store" } });
  }
  if (!key) return json(503, "请在 Netlify 环境变量中配置 PROXY_KEY，并重新部署");
  if (request.headers.get("x-proxy-key") !== key) return json(401, "代理访问密钥错误或缺失");

  const route = resolveUpstream(incoming.pathname);
  if (!route) return json(404, "支持 /api/v1/*、/api/v2/*、/auth/token、/image/*");
  if (!route.methods.includes(request.method)) return json(405, "该入口不支持此请求方法");
  // 固定上游，禁止传入任意目标 URL；URL 规范化后再检查，避免路径穿越。
  if ((route.image && !route.url.pathname.startsWith(incoming.pathname.slice(6))) ||
      (!route.image && incoming.pathname.startsWith("/api/") && !/^\/v[12]\//.test(route.url.pathname))) {
    return json(400, "无效路径");
  }
  route.url.search = incoming.search;
  const headers = new Headers();
  for (const name of REQUEST_HEADERS) {
    if (request.headers.has(name)) headers.set(name, request.headers.get(name));
  }
  if (route.image) {
    headers.set("referer", "https://www.pixiv.net/");
    headers.delete("authorization");
  }
  try {
    const upstream = await fetcher(route.url, {
      method: request.method,
      headers,
      body: request.method === "POST" ? await request.arrayBuffer() : undefined,
      // 不跟随跳转，避免把认证头带到意外域名，也避免让本机跳回 Pixiv。
      redirect: "manual",
      signal: AbortSignal.timeout(25000),
    });
    if (upstream.status >= 300 && upstream.status < 400 && upstream.status !== 304) {
      await upstream.body?.cancel();
      return json(502, `Pixiv 返回跳转 (${upstream.status})，请检查上游访问限制`);
    }
    const responseHeaders = new Headers({ "cache-control": "no-store" });
    for (const name of RESPONSE_HEADERS) {
      if (upstream.headers.has(name)) responseHeaders.set(name, upstream.headers.get(name));
    }
    // 流式转发，避免把整张原图读入内存。不透传可能不再匹配响应体的压缩/长度头。
    return new Response(upstream.body, { status: upstream.status, headers: responseHeaders });
  } catch (error) {
    return json(error?.name === "TimeoutError" ? 504 : 502, "代理连接 Pixiv 失败或超时");
  }
}

export default (request) => handle(request, { key: Netlify.env.get("PROXY_KEY") });
