import assert from "node:assert/strict";
import test from "node:test";
import { route } from "../netlify/edge-functions/gateway.js";

const host = "https://combined.example";

test("Gemini streams through the fixed Google upstream using caller credentials", async () => {
  const request = new Request(host + "/v1beta/models/example:streamGenerateContent?alt=sse", {
    method: "POST",
    headers: { "x-goog-api-key": "mock-gemini", "x-proxy-key": "mock-pixiv" },
    body: "{}",
  });
  const response = await route(request, {
    key: "mock-pixiv",
    fetcher: async (url, init) => {
      assert.equal(url.href, "https://generativelanguage.googleapis.com/v1beta/models/example:streamGenerateContent?alt=sse");
      assert.equal(init.headers.get("x-goog-api-key"), "mock-gemini");
      assert.equal(init.headers.has("x-proxy-key"), false);
      assert.equal(await new Response(init.body).text(), "{}");
      assert.equal(init.redirect, "manual");
      return new Response("data: {}\n\n", { headers: { "content-type": "text/event-stream" } });
    },
  });
  assert.equal(response.headers.get("content-type"), "text/event-stream");
  assert.equal(await response.text(), "data: {}\n\n");
});

test("Gemini credentials and Pixiv credentials are independent", async () => {
  const options = { key: "mock-pixiv", fetcher: () => assert.fail("Unauthorized request went upstream") };
  const gemini = await route(new Request(host + "/v1beta/models", {
    headers: { "x-proxy-key": "mock-pixiv" },
  }), options);
  const pixiv = await route(new Request(host + "/api/v1/search/illust", {
    headers: { "x-goog-api-key": "mock-gemini" },
  }), options);
  assert.equal(gemini.status, 401);
  assert.equal(pixiv.status, 401);
});

test("Pixiv retains its existing paths and the root reaches the static page", async () => {
  const response = await route(new Request(host + "/api/v1/search/illust?word=sky", {
    headers: { "x-proxy-key": "mock-pixiv" },
  }), {
    key: "mock-pixiv",
    fetcher: async (url) => {
      assert.equal(url.href, "https://app-api.pixiv.net/v1/search/illust?word=sky");
      return Response.json({ illusts: [] });
    },
  });
  assert.deepEqual(await response.json(), { illusts: [] });
  assert.equal(await (await route(new Request(host), { next: () => new Response("home") })).text(), "home");
});
