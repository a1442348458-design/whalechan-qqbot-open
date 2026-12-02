import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import ElementPlus from "element-plus";
import PetpetTestDialog from "@/views/module_qqbot/petpet/components/PetpetTestDialog.vue";

const api = vi.hoisted(() => ({ templates: vi.fn(), render: vi.fn(), avatar: vi.fn() }));
vi.mock("@/api/module_qqbot/petpet", () => ({ PetpetAPI: api }));
let wrapper: ReturnType<typeof mount>;
const preview = {
  template: "roll",
  data_url: "data:image/gif;base64,R0lG",
  filename: "petpet-roll.gif",
};

beforeEach(async () => {
  vi.clearAllMocks();
  api.templates.mockResolvedValue({
    data: {
      data: {
        templates: [{ key: "roll", aliases: ["滚", "推"], type: "GIF", avatar_count: 1 }],
        avatars: { from: "data:image/png;base64,QQ==", to: "data:image/png;base64,Qg==" },
      },
    },
  });
  api.render.mockResolvedValue({ data: { data: preview } });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url) => ({ blob: async () => new Blob([url], { type: "image/png" }) }))
  );
  wrapper = mount(PetpetTestDialog, {
    props: {
      modelValue: true,
      initialTemplate: "roll",
      templates: [
        {
          key: "roll",
          aliases: ["滚"],
          type: "GIF",
          avatar_count: 1,
          meaning: "玩笑地推滚目标",
          usage: "熟人互怼时",
          tags: ["调侃"],
          avatar_roles: ["TO"],
          avatar_rule: "目标头像",
          default_texts: [],
        },
      ],
      defaultAvatars: { from: "data:image/png;base64,QQ==", to: "data:image/png;base64,Qg==" },
    },
    global: {
      plugins: [ElementPlus],
      stubs: {
        ElDialog: {
          props: ["modelValue"],
          template: '<div v-if="modelValue"><slot /><footer><slot name="footer" /></footer></div>',
        },
      },
    },
  });
  await flushPromises();
});
afterEach(() => {
  wrapper.unmount();
  vi.unstubAllGlobals();
});

async function click(label: string) {
  await wrapper
    .findAll("button")
    .find((button) => button.text().includes(label))!
    .trigger("click");
  await flushPromises();
}

describe("Petpet 本地测试页", () => {
  it("预置两张头像，默认滚模板一键合成并显示可下载的 GIF", async () => {
    expect(wrapper.findAll(".avatar-preview")).toHaveLength(2);
    await wrapper.find("form").trigger("submit");
    await flushPromises();
    const form = api.render.mock.calls[0]![0] as FormData;
    expect(form.get("template")).toBe("roll");
    expect((form.get("from_avatar") as File).name).toBe("预置头像 A");
    expect((form.get("to_avatar") as File).name).toBe("预置头像 B");
    expect(wrapper.find(".result-image img").attributes("src")).toBe(preview.data_url);
    expect(wrapper.find("a[download]").attributes("download")).toBe(preview.filename);
    expect(wrapper.find("a[download]").attributes("href")).toBe(preview.data_url);
    expect(wrapper.find("a[download]").text()).toBe("保存到本地");
    expect(wrapper.find("footer").text()).toContain("一键合成");
  });

  it("交换头像后提交顺序随预览交换，恢复后回到默认头像", async () => {
    await click("交换两张头像");
    await wrapper.find("form").trigger("submit");
    await flushPromises();
    const form = api.render.mock.calls[0]![0] as FormData;
    expect((form.get("to_avatar") as File).name).toBe("预置头像 A");
    expect(wrapper.findAll(".avatar-preview")[1]!.attributes("src")).toContain("QQ==");
    await click("恢复预置头像");
    expect(wrapper.findAll(".avatar-preview")[1]!.attributes("src")).toContain("Qg==");
  });

  it("合成期间防止重复提交，失败后允许重试", async () => {
    let reject: (reason?: unknown) => void;
    api.render.mockReturnValue(
      new Promise((_, onReject) => {
        reject = onReject;
      })
    );
    await wrapper.find("form").trigger("submit");
    await flushPromises();
    await wrapper.find("form").trigger("submit");
    expect(api.render).toHaveBeenCalledTimes(1);
    reject!(new Error("render failed"));
    await flushPromises();
    api.render.mockResolvedValue({ data: { data: preview } });
    await wrapper.find("form").trigger("submit");
    await flushPromises();
    expect(api.render).toHaveBeenCalledTimes(2);
  });

  it("替换目标头像后上传用户选中的文件", async () => {
    const file = new File(["local avatar"], "downloaded-avatar.png", { type: "image/png" });
    const input = wrapper.findAll('input[type="file"]')[1]!;
    Object.defineProperty(input.element, "files", { value: [file], configurable: true });
    await input.trigger("change");
    await vi.waitFor(() => expect(wrapper.text()).toContain(file.name));
    await wrapper.find("form").trigger("submit");
    await flushPromises();
    const data = api.render.mock.calls[0]![0] as FormData;
    expect((data.get("to_avatar") as File).name).toBe(file.name);
  });

  it("填写 QQ 号后直接合成会先获取头像，并与预览使用同一张图片", async () => {
    const qqAvatar = "data:image/png;base64,Q1E=";
    api.avatar.mockResolvedValue({
      data: { data: { data_url: qqAvatar, filename: "qq-123456.png" } },
    });
    await wrapper.find('input[aria-label="目标QQ号"]').setValue("123456");
    await wrapper.find("form").trigger("submit");
    await flushPromises();
    expect(api.avatar).toHaveBeenCalledWith("123456");
    expect(wrapper.findAll(".avatar-preview")[1]!.attributes("src")).toBe(qqAvatar);
    expect((api.render.mock.lastCall![0].get("to_avatar") as File).name).toBe("qq-123456.png");
    await wrapper.find("form").trigger("submit");
    await flushPromises();
    expect(api.avatar).toHaveBeenCalledTimes(1);
  });

  it("QQ 号无效或获取失败时阻止合成，允许修改后重试", async () => {
    const input = wrapper.find('input[aria-label="目标QQ号"]');
    await input.setValue("abc");
    await wrapper.find("form").trigger("submit");
    await flushPromises();
    expect(api.avatar).not.toHaveBeenCalled();
    expect(api.render).not.toHaveBeenCalled();
    api.avatar.mockRejectedValueOnce(new Error("avatar unavailable"));
    await input.setValue("123456");
    await wrapper.find("form").trigger("submit");
    await flushPromises();
    expect(api.render).not.toHaveBeenCalled();
    expect(wrapper.find("footer button:last-child").attributes("disabled")).toBeUndefined();
  });
});
