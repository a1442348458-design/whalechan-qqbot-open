import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import * as Vue from "vue";
import ElementPlus, { ElDialog, ElMessageBox, ElRadioGroup, ElUpload } from "element-plus";
import BroadcastPage from "@/views/module_qqbot/broadcast/index.vue";

const mocks = vi.hoisted(() => ({ groups: vi.fn(), status: vi.fn(), start: vi.fn() }));
vi.mock("@/api/module_qqbot/subscription", () => ({ default: { getGroups: mocks.groups } }));
vi.mock("@/api/module_qqbot/broadcast", () => ({
  default: { status: mocks.status, start: mocks.start },
}));

const groups = [
  { group_id: 1, group_name: "测试一群", member_count: 10 },
  { group_id: 2, group_name: "测试二群", member_count: 20 },
  { group_id: 3, group_name: "其他群", member_count: 30 },
];
let wrapper: ReturnType<typeof mount>;

beforeEach(async () => {
  vi.clearAllMocks();
  localStorage.clear();
  // 应用构建时由 AutoImport 提供这些 Vue API；测试配置只启用了 Vue 编译器。
  for (const key of [
    "ref",
    "computed",
    "nextTick",
    "onMounted",
    "onActivated",
    "onDeactivated",
    "onBeforeUnmount",
  ] as const) {
    vi.stubGlobal(key, Vue[key]);
  }
  mocks.groups.mockResolvedValue({ data: { data: groups } });
  mocks.status.mockResolvedValue({ data: { data: null } });
  wrapper = mount(BroadcastPage, {
    global: { plugins: [ElementPlus], directives: { hasPerm: () => {} } },
  });
  await flushPromises();
  wrapper.findComponent(ElRadioGroup).vm.$emit("update:modelValue", "selected");
  await Vue.nextTick();
});

afterEach(() => {
  wrapper?.unmount();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function selectedIds() {
  return wrapper
    .findAll("tbody tr.el-table__row")
    .filter(
      (row) =>
        row.find('input[type="checkbox"]').exists() &&
        (row.find('input[type="checkbox"]').element as HTMLInputElement).checked
    )
    .map((row) => Number(row.get("td:nth-child(3)").text()))
    .sort();
}

async function selectFirstAndThirdGroups() {
  await wrapper.get('tbody tr.el-table__row:nth-child(1) input[type="checkbox"]').setValue(true);
  await wrapper.get('tbody tr.el-table__row:nth-child(3) input[type="checkbox"]').setValue(true);
}

async function clickButton(label: string) {
  const button = wrapper.findAll("button").find((element) => element.text() === label);
  expect(button, `未找到按钮：${label}`).toBeDefined();
  await button!.trigger("click");
  await flushPromises();
}

describe("群发页面群聊选择", () => {
  it("复用上次任务群聊并跳过已退出的群", async () => {
    mocks.status.mockResolvedValue({
      data: {
        data: {
          state: "completed",
          total: 2,
          completed: 2,
          results: [{ group_id: 2 }, { group_id: 99 }],
        },
      },
    });
    wrapper.unmount();
    wrapper = mount(BroadcastPage, {
      global: { plugins: [ElementPlus], directives: { hasPerm: () => {} } },
    });
    await flushPromises();
    const dialog = wrapper
      .findAllComponents(ElDialog)
      .find((item) => item.props("title") === "最近群发结果")!;
    expect(dialog.props("modelValue")).toBe(false);
    await clickButton("最近群发：已完成 · 2/2 · 查看详情");
    expect(dialog.props("modelValue")).toBe(true);
    await clickButton("复用上次群聊（2）");
    expect(selectedIds()).toEqual([2]);
    expect(mocks.start).not.toHaveBeenCalled();
  });

  it("保存固定组合，清空后应用并可删除", async () => {
    await selectFirstAndThirdGroups();
    vi.spyOn(ElMessageBox, "prompt").mockResolvedValue(
      Object.assign("confirm" as const, { value: "通知群", action: "confirm" as const })
    );
    await clickButton("保存当前组合");
    expect(JSON.parse(localStorage.getItem("qqbot-broadcast-presets")!)).toEqual([
      { name: "通知群", ids: [1, 3] },
    ]);
    await clickButton("清空选择");
    await clickButton("应用组合");
    expect(selectedIds()).toEqual([1, 3]);
    vi.spyOn(ElMessageBox, "confirm").mockResolvedValue(
      Object.assign("confirm" as const, { value: "", action: "confirm" as const })
    );
    await clickButton("删除组合");
    expect(JSON.parse(localStorage.getItem("qqbot-broadcast-presets")!)).toEqual([]);
  });

  it.each(["图文通知", ""])("支持图片与文字一起发送，也支持纯图片（文字：%s）", async (text) => {
    await selectFirstAndThirdGroups();
    await wrapper.get("textarea").setValue(text);
    const raw = Object.assign(new File(["image"], "a.png", { type: "image/png" }), { uid: 1 });
    const image = {
      uid: 1,
      name: raw.name,
      raw,
      url: "https://example.com/a.png",
      status: "ready" as const,
    };
    wrapper.findComponent(ElUpload).vm.$emit("update:fileList", [image]);
    await Vue.nextTick();
    vi.spyOn(ElMessageBox, "confirm").mockResolvedValue(
      Object.assign("confirm" as const, { value: "", action: "confirm" as const })
    );
    mocks.start.mockResolvedValue({ data: { data: { state: "completed", image_count: 1 } } });
    await clickButton("发送到 2 个群");
    expect(
      wrapper
        .findAllComponents(ElDialog)
        .find((item) => item.props("title") === "最近群发结果")!
        .props("modelValue")
    ).toBe(true);
    expect(mocks.start).toHaveBeenCalledWith({
      text,
      group_ids: [1, 3],
      interval: 1,
      images: [raw],
    });
  });

  it("拒绝非图片附件，并在确认取消时保留草稿不发送", async () => {
    await selectFirstAndThirdGroups();
    const upload = wrapper.findComponent(ElUpload);
    const raw = Object.assign(new File(["bad"], "a.txt", { type: "text/plain" }), { uid: 2 });
    const image = { uid: 2, name: raw.name, raw, status: "ready" as const };
    upload.vm.$emit("update:fileList", [image]);
    await Vue.nextTick();
    upload.props("onChange")!(image, [image]);
    await Vue.nextTick();
    const sendButton = wrapper
      .findAll("button")
      .find((button) => button.text() === "发送到 2 个群");
    expect(sendButton!.attributes("disabled")).toBeDefined();
    await wrapper.get("textarea").setValue("保留草稿");
    vi.spyOn(ElMessageBox, "confirm").mockRejectedValue("cancel");
    await clickButton("发送到 2 个群");
    expect(mocks.start).not.toHaveBeenCalled();
    expect((wrapper.get("textarea").element as HTMLTextAreaElement).value).toBe("保留草稿");
  });

  it("反选当前筛选结果，并保留被筛选隐藏的已选群", async () => {
    await selectFirstAndThirdGroups();
    await wrapper.find('input[placeholder^="筛选群名称"]').setValue("测试");
    await clickButton("反选当前结果");
    expect(wrapper.text()).toContain("已选 2 个");
    await wrapper.find('input[placeholder^="筛选群名称"]').setValue("");
    expect(selectedIds()).toEqual([2, 3]);
    await wrapper.find('input[placeholder^="筛选群名称"]').setValue("测试");
    await clickButton("反选当前结果");
    await wrapper.find('input[placeholder^="筛选群名称"]').setValue("");
    expect(selectedIds()).toEqual([1, 3]);
    expect(mocks.start).not.toHaveBeenCalled();
  });

  it("支持全选当前结果和清空全部选择", async () => {
    await wrapper.find('input[placeholder^="筛选群名称"]').setValue("测试");
    await clickButton("全选当前结果");
    expect(selectedIds()).toEqual([1, 2]);
    await clickButton("清空选择");
    expect(selectedIds()).toEqual([]);
    await wrapper.find('input[placeholder^="筛选群名称"]').setValue("不存在的群");
    const invert = wrapper.findAll("button").find((element) => element.text() === "反选当前结果");
    expect(invert!.attributes("disabled")).toBeDefined();
  });

  it("刷新群列表后保留仍有效的选择，移除已退出的群", async () => {
    await selectFirstAndThirdGroups();
    mocks.groups.mockResolvedValueOnce({ data: { data: groups.slice(1) } });
    await clickButton("刷新群列表");
    expect(selectedIds()).toEqual([3]);
    expect(wrapper.text()).toContain("已选 1 个");
  });
});
