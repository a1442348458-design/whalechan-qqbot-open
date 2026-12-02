import { afterEach, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import { defineComponent, h } from "vue";
import ElementPlus from "element-plus";
import { renderTableOperationCell, type TableOperationAction } from "@/utils/table";

vi.mock("@/utils/checkPerm", () => ({
  checkPerm: (permission?: string) => permission !== "denied",
}));

const originalWidth = window.innerWidth;
afterEach(() => {
  Object.defineProperty(window, "innerWidth", { value: originalWidth, configurable: true });
});

it("操作列显示单行文字，保留权限、禁用、更多菜单和行点击隔离", async () => {
  Object.defineProperty(window, "innerWidth", { value: 1200, configurable: true });
  const run = vi.fn(),
    rowClick = vi.fn();
  const actions: TableOperationAction[] = [
    { key: "view", label: "查看", artType: "view", run },
    { key: "edit", label: "编辑", artType: "edit", disabled: true, run },
    { key: "hidden", label: "无权限", artType: "edit", perm: "denied", run },
    { key: "delete", label: "删除", artType: "delete", run },
    { key: "archive", label: "归档", artType: "more", run },
  ];
  const component = defineComponent({
    setup: () => () =>
      h("div", { onClick: rowClick }, [
        renderTableOperationCell(actions, { wrapperClass: "inline-flex flex-wrap" }),
      ]),
  });
  const wrapper = mount(component, { global: { plugins: [ElementPlus] }, attachTo: document.body });
  expect(wrapper.text()).toContain("查看编辑删除更多");
  expect(wrapper.text()).not.toContain("无权限");
  expect(wrapper.find(".el-space").exists()).toBe(true);
  expect(wrapper.findAll(".el-space__item")).toHaveLength(4);
  expect(wrapper.find(".flex-nowrap").exists()).toBe(false);
  expect(wrapper.find("svg").exists()).toBe(false);
  await wrapper
    .findAll("button")
    .find((button) => button.text() === "查看")!
    .trigger("click");
  expect(run).toHaveBeenCalledTimes(1);
  expect(rowClick).not.toHaveBeenCalled();
  expect(
    wrapper
      .findAll("button")
      .find((button) => button.text() === "编辑")!
      .attributes("disabled")
  ).toBeDefined();
  await wrapper
    .findAll("button")
    .find((button) => button.text() === "更多")!
    .trigger("click");
  await flushPromises();
  expect(document.body.textContent).toContain("归档");
  wrapper.unmount();
});
