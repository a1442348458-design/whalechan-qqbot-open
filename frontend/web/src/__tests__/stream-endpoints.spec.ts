import { afterEach, describe, expect, it, vi } from "vitest";
import { httpEndpoint, webSocketEndpoint } from "@utils/sse";

vi.mock("@utils/auth", () => ({ Auth: {} }));

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("stream endpoints", () => {
  it.each([
    ["http://127.0.0.1:8090", "ws://127.0.0.1:8090"],
    ["https://bot.example.com", "wss://bot.example.com"],
  ])("uses the browser origin when the endpoint is empty", (origin, websocket) => {
    vi.stubEnv("VITE_APP_WS_ENDPOINT", "");
    vi.stubGlobal("window", { location: { origin } });

    expect(webSocketEndpoint()).toBe(websocket);
    expect(httpEndpoint()).toBe(origin);
  });

  it("keeps the configured endpoint for split deployments", () => {
    vi.stubEnv("VITE_APP_WS_ENDPOINT", "wss://api.example.com");

    expect(webSocketEndpoint()).toBe("wss://api.example.com");
    expect(httpEndpoint()).toBe("https://api.example.com");
  });
});
