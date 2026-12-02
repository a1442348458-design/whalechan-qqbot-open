import source from "../views/module_qqbot/plugin/index.vue?raw";
import { describe, expect, it, vi } from "vitest";
import { mount } from "@vue/test-utils";
import { defineComponent } from "vue";

// 直接编译页面的操作插槽，防止无指令的 template 把按钮变为不可见内容。
const start = source.indexOf('<template #operation="{ row }">');
const slot = source.slice(start, source.indexOf("</FaTable>", start));

describe("插件操作列", () => {
  it.each([true, false])("显示已加载=%s 插件的按钮且能重载", async (loaded) => {
    const reload = vi.fn();
    const wrapper = mount(
      defineComponent({
        template: `<TestTable>${slot}</TestTable>`,
        setup: () => ({ PERM_UPDATE: "module_qqbot:bot:update", handleReloadOne: reload }),
      }),
      {
        global: {
          directives: { hasPerm: () => {} },
          components: {
            TestTable: defineComponent({
              setup: () => ({ row: { name: "petpet", loaded } }),
              template: '<div><slot name="operation" :row="row" /></div>',
            }),
            ElButton: defineComponent({ template: "<button><slot /></button>" }),
          },
        },
      }
    );
    expect(wrapper.find("template").exists()).toBe(false);
    expect(wrapper.findAll("button").map((button) => button.text())).toEqual(
      loaded ? ["重载", "名单", "卸载"] : ["加载", "名单"]
    );
    await wrapper.get("button").trigger("click");
    expect(reload).toHaveBeenCalledWith({ name: "petpet", loaded });
    wrapper.unmount();
  });
});
