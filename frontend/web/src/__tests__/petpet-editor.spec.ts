import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import ElementPlus, { ElMessageBox } from "element-plus";
import PetpetEditor from "@/views/module_qqbot/petpet_editor/index.vue";

const api = vi.hoisted(() => ({ split: vi.fn(), previewDraft: vi.fn(), saveDraft: vi.fn() }));
vi.mock("@/api/module_qqbot/petpet", () => ({ PetpetAPI: api }));
vi.mock("vue-router", () => ({ onBeforeRouteLeave: vi.fn() }));
let wrapper: ReturnType<typeof mount>;
afterEach(() => wrapper?.unmount());
beforeEach(() => vi.clearAllMocks());

it("圆形区域可用四角手柄缩放，删除选中位置无需确认", async () => {
  api.split.mockResolvedValue({
    data: {
      data: {
        frames: [0, 1].map(() => ({ image: "data:image/png;base64,QQ==", box: [0, 0, 0, 0] })),
        width: 100,
        height: 80,
        delay: 65,
      },
    },
  });
  api.previewDraft.mockResolvedValue({
    data: {
      data: {
        template: "my_pet",
        data_url: "data:image/png;base64,QQ==",
        filename: "my_pet.png",
      },
    },
  });
  wrapper = mount(PetpetEditor, {
    global: { plugins: [ElementPlus], directives: { hasPerm: {} } },
  });
  const input = wrapper.find('input[type="file"]');
  Object.defineProperty(input.element, "files", {
    value: [new File(["image"], "test.png", { type: "image/png" })],
  });
  await input.trigger("change");
  await flushPromises();
  async function click(label: string) {
    await wrapper
      .findAll("button")
      .find((b) => b.text().includes(label))!
      .trigger("click");
    await flushPromises();
  }
  for (const [i, value] of [10, 10, 30, 30].entries()) {
    const field = wrapper.findAll(".box-fields input")[i]!;
    await field.setValue(String(value));
    await field.trigger("change");
  }
  const svg = wrapper.find(".drawing-stage svg");
  vi.spyOn(svg.element, "getBoundingClientRect").mockReturnValue({
    left: 0,
    top: 0,
    width: 100,
    height: 80,
  } as DOMRect);
  Object.defineProperty(svg.element, "setPointerCapture", { value: vi.fn() });
  async function resize(corner: string, from: number[], to: number[]) {
    wrapper.find(`.resize-handle[data-corner="${corner}"]`).element.dispatchEvent(
      new MouseEvent("pointerdown", {
        bubbles: true,
        button: 0,
        clientX: from[0],
        clientY: from[1],
      })
    );
    svg.element.dispatchEvent(
      new MouseEvent("pointermove", { bubbles: true, clientX: to[0], clientY: to[1] })
    );
    svg.element.dispatchEvent(new MouseEvent("pointerup", { bubbles: true }));
    await flushPromises();
    await click("生成动态");
    return api.previewDraft.mock.lastCall![0].frames[0].box;
  }
  expect(await resize("se", [40, 40], [60, 55])).toEqual([10, 10, 50, 50]);
  expect(await resize("nw", [10, 10], [30, 25])).toEqual([25, 25, 35, 35]);
  expect(await resize("se", [60, 60], [200, 200])).toEqual([25, 25, 55, 55]);
  expect(wrapper.findAll(".avatar-region")).toHaveLength(1);
  const confirm = vi.spyOn(ElMessageBox, "confirm");
  await click("新增头像位置");
  await click("删除选中位置");
  expect(confirm).not.toHaveBeenCalled();
  expect(wrapper.findAll(".avatar-region")).toHaveLength(1);
  await click("生成动态");
  expect(
    api.previewDraft.mock.lastCall![0].frames.every(
      (frame: { boxes: unknown[] }) => frame.boxes.length === 1
    )
  ).toBe(true);
  confirm.mockRestore();
});

it("上传后可精确设置区域，预览与保存提交同一份模板", async () => {
  api.split.mockResolvedValue({
    data: {
      data: {
        frames: [
          { image: "data:image/png;base64,QQ==", box: [0, 0, 0, 0] },
          { image: "data:image/png;base64,Qg==", box: [0, 0, 0, 0] },
        ],
        width: 100,
        height: 80,
        delay: 60,
      },
    },
  });
  api.previewDraft.mockResolvedValue({
    data: {
      data: { template: "my_pet", data_url: "data:image/png;base64,Qg==", filename: "my_pet.png" },
    },
  });
  api.saveDraft.mockResolvedValue({ data: {} });
  wrapper = mount(PetpetEditor, {
    global: { plugins: [ElementPlus], directives: { hasPerm: {} } },
  });
  expect(wrapper.find(".preview-avatar-form.el-form--label-top").exists()).toBe(true);
  const input = wrapper.find('input[type="file"]');
  Object.defineProperty(input.element, "files", {
    value: [new File(["image"], "test.png", { type: "image/png" })],
    configurable: true,
  });
  await input.trigger("change");
  await flushPromises();
  expect(wrapper.find(".drawing-stage svg circle").exists()).toBe(true);
  await wrapper
    .findAll(".el-radio-button")
    .find((button) => button.text() === "矩形")!
    .find('input[type="radio"]')
    .setValue(true);
  const fields = wrapper.findAll(".box-fields input");
  for (const [index, value] of [10, 20, 30, 40].entries()) {
    await fields[index]!.setValue(String(value));
    await fields[index]!.trigger("change");
  }
  async function click(text: string) {
    await wrapper
      .findAll("button")
      .find((b) => b.text().includes(text))!
      .trigger("click");
    await flushPromises();
  }
  await click("生成动态");
  expect(api.previewDraft.mock.calls[0]![0].frames[0].box).toEqual([10, 20, 30, 40]);
  expect(wrapper.find(".preview-image").attributes("src")).toBe("data:image/png;base64,Qg==");
  await click("保存为新模板");
  expect(api.saveDraft.mock.calls[0]![0]).toEqual(api.previewDraft.mock.calls[0]![0]);
  expect(wrapper.find("a[download]").attributes("download")).toBe("my_pet.png");
  expect(wrapper.find(".upload-filename").text()).toBe("test.png");
  await wrapper
    .findAll(".el-radio-button")
    .find((button) => button.text() === "圆形")!
    .find('input[type="radio"]')
    .setValue(true);
  await flushPromises();
  expect(wrapper.find(".drawing-stage svg circle").exists()).toBe(true);
  expect(wrapper.find(".drawing-stage svg rect.avatar-region").exists()).toBe(false);
  expect(wrapper.find(".drawing-stage svg circle").attributes("r")).toBe("15");
  await click("生成动态");
  expect(api.previewDraft.mock.lastCall![0].round).toBe(true);
  expect(api.previewDraft.mock.lastCall![0].frames[0].box).toEqual([10, 20, 30, 30]);
  const svg = wrapper.find(".drawing-stage svg");
  vi.spyOn(svg.element, "getBoundingClientRect").mockReturnValue({
    left: 0,
    top: 0,
    width: 200,
    height: 160,
  } as DOMRect);
  Object.defineProperty(svg.element, "setPointerCapture", { value: vi.fn() });
  async function drag(shape: string, x: number, y: number) {
    wrapper
      .find(shape)
      .element.dispatchEvent(
        new MouseEvent("pointerdown", { bubbles: true, button: 0, clientX: 40, clientY: 60 })
      );
    svg.element.dispatchEvent(
      new MouseEvent("pointermove", { bubbles: true, clientX: x, clientY: y })
    );
    svg.element.dispatchEvent(new MouseEvent("pointerup", { bubbles: true }));
    await flushPromises();
    await click("生成动态");
  }
  await drag(".avatar-region", 80, 80);
  expect(api.previewDraft.mock.lastCall![0].frames[0].box).toEqual([30, 30, 30, 30]);
  await wrapper
    .findAll(".el-radio-button")
    .find((button) => button.text() === "矩形")!
    .find('input[type="radio"]')
    .setValue(true);
  await drag(".avatar-region", 1000, -100);
  expect(api.previewDraft.mock.lastCall![0].frames[0].box).toEqual([70, 0, 30, 30]);
  svg.element.dispatchEvent(
    new MouseEvent("pointerdown", { bubbles: true, button: 0, clientX: 10, clientY: 10 })
  );
  svg.element.dispatchEvent(
    new MouseEvent("pointermove", { bubbles: true, clientX: 40, clientY: 80 })
  );
  svg.element.dispatchEvent(new MouseEvent("pointerup", { bubbles: true }));
  await flushPromises();
  await click("生成动态");
  expect(wrapper.findAll(".avatar-region")).toHaveLength(2);
  let payload = api.previewDraft.mock.lastCall![0];
  expect(payload.frames[0].boxes).toEqual([
    [70, 0, 30, 30],
    [5, 5, 35, 35],
  ]);
  expect(payload.slots.map((slot: { role: string }) => slot.role)).toEqual(["TO", "FROM"]);
  const confirm = vi.spyOn(ElMessageBox, "confirm").mockResolvedValue("confirm" as never);
  expect(payload.slots[1].round).toBe(true);
  await click("当前帧全部位置应用到所有帧");
  await click("生成动态");
  expect(api.previewDraft.mock.lastCall![0].frames[1].boxes).toEqual([
    [70, 0, 30, 30],
    [5, 5, 35, 35],
  ]);
  confirm.mockRestore();
  await click("位置 1");
  await wrapper
    .findAll(".el-radio-button")
    .find((button) => button.text() === "发起者")!
    .find('input[type="radio"]')
    .setValue(true);
  await click("位置 2");
  await wrapper
    .findAll(".el-radio-button")
    .find((button) => button.text() === "被 @ 者")!
    .find('input[type="radio"]')
    .setValue(true);
  await click("生成动态");
  payload = api.previewDraft.mock.lastCall![0];
  expect(payload.slots.map((slot: { role: string }) => slot.role)).toEqual(["FROM", "TO"]);
  expect(payload.frames[0].boxes).toEqual([
    [70, 0, 30, 30],
    [5, 5, 35, 35],
  ]);
  await click("位置 1");
  await click("下一帧");
  await wrapper.find(".box-fields input").setValue("60");
  await wrapper.find(".box-fields input").trigger("change");
  await click("生成动态");
  payload = api.previewDraft.mock.lastCall![0];
  expect(payload.frames[0].boxes).toEqual([
    [70, 0, 30, 30],
    [5, 5, 35, 35],
  ]);
  expect(payload.frames[1].boxes).toEqual([
    [60, 0, 30, 30],
    [5, 5, 35, 35],
  ]);
});
