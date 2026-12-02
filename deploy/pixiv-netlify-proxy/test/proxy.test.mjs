import test from "node:test";
import assert from "node:assert/strict";
import { handle } from "../netlify/edge-functions/proxy.js";

const key = "local-test-key";
const req = (path, options = {}) => new Request(`https://proxy.example${path}`, {
  ...options, headers: { "x-proxy-key": key, ...options.headers },
});

test("health only reports configuration; auth rejects before fetching", async () => {
  assert.deepEqual(await (await handle(req("/health"), { key })).json(),
    { ok: true, configured: true, upstreamTested: false });
  assert.equal((await handle(req("/api/v1/search/illust"), {})).status, 503);
  assert.equal((await handle(new Request("https://proxy.example/api/v1/search/illust"), { key })).status, 401);
});

test("search forwards query and Pixiv auth, but never the proxy key", async () => {
  const response = await handle(req("/api/v1/search/illust?word=landscape&sort=date_desc", {
    headers: { authorization: "Bearer pixiv-token" },
  }), { key, fetcher: async (url, options) => {
    assert.equal(url.href, "https://app-api.pixiv.net/v1/search/illust?word=landscape&sort=date_desc");
    assert.equal(options.headers.get("authorization"), "Bearer pixiv-token");
    assert.equal(options.headers.has("x-proxy-key"), false);
    assert.equal(options.redirect, "manual");
    return Response.json({ illusts: [] });
  } });
  assert.deepEqual(await response.json(), { illusts: [] });
});

test("OAuth preserves POST body and client hash headers", async () => {
  await handle(req("/auth/token", { method: "POST", body: "grant_type=refresh_token&refresh_token=test",
    headers: { "content-type": "application/x-www-form-urlencoded", "x-client-hash": "hash" },
  }), { key, fetcher: async (url, options) => {
    assert.equal(url.href, "https://oauth.secure.pixiv.net/auth/token");
    assert.equal(options.method, "POST");
    assert.equal(new TextDecoder().decode(options.body), "grant_type=refresh_token&refresh_token=test");
    assert.equal(options.headers.get("x-client-hash"), "hash");
    return Response.json({ access_token: "test" });
  } });
});

test("image bytes are preserved and referer added, credentials removed", async () => {
  const response = await handle(req("/image/img-original/img/2026/01/01/00/00/00/123_p0.png", {
    headers: { authorization: "Bearer private" },
  }), { key, fetcher: async (url, options) => {
    assert.equal(url.host, "i.pximg.net");
    assert.equal(options.headers.get("referer"), "https://www.pixiv.net/");
    assert.equal(options.headers.has("authorization"), false);
    return new Response(new Uint8Array([0, 1, 255]), { headers: { "content-type": "image/png" } });
  } });
  assert.deepEqual(new Uint8Array(await response.arrayBuffer()), new Uint8Array([0, 1, 255]));
  assert.equal(response.headers.get("content-type"), "image/png");
});

test("unsupported targets, writes, redirects and network errors are contained", async () => {
  assert.equal((await handle(req("/https://example.com"), { key })).status, 404);
  // URL 先规范化为 /auth/token；GET 不能调用认证 POST 入口。
  assert.equal((await handle(req("/api/v1/../../auth/token"), { key })).status, 405);
  assert.equal((await handle(req("/api/v1/follow/add", { method: "POST" }), { key })).status, 405);
  assert.equal((await handle(req("/api/v1/test"), { key,
    fetcher: async () => Response.redirect("https://other.example", 302) })).status, 502);
  assert.equal((await handle(req("/api/v1/test"), { key,
    fetcher: async () => { throw new Error("secret must not leak"); } })).status, 502);
});
