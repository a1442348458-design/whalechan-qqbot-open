import { beforeEach, describe, expect, it, vi } from "vitest";
import BroadcastAPI from "@/api/module_qqbot/broadcast";

const mocks = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("@utils", () => ({ request: mocks.request }));
beforeEach(() => vi.clearAllMocks());

describe("群发请求", () => {
  it("图文使用 multipart，同时传递所有群号和原始图片", () => {
    const image = new File(["image"], "a.png", { type: "image/png" });
    BroadcastAPI.start({ text: "通知", group_ids: [1, 2], interval: 1, images: [image] });
    const config = mocks.request.mock.calls[0]![0];
    expect(config.url).toBe("/qqbot/broadcast/start-with-images");
    const form = config.data as FormData;
    expect(form.get("text")).toBe("通知");
    expect(form.getAll("group_ids")).toEqual(["1", "2"]);
    expect(form.getAll("images")).toEqual([image]);
  });

  it("纯文字继续使用原来的 JSON 接口", () => {
    BroadcastAPI.start({ text: "通知", group_ids: [1], interval: 1, images: [] });
    expect(mocks.request).toHaveBeenCalledWith(
      expect.objectContaining({
        url: "/qqbot/broadcast/start",
        data: { text: "通知", group_ids: [1], interval: 1 },
      })
    );
  });
});
