import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import { computed, defineComponent, h, ref } from "vue";
import ElementPlus from "element-plus";
import PetpetPage from "@/views/module_qqbot/petpet/index.vue";
import PetpetTestDialog from "@/views/module_qqbot/petpet/components/PetpetTestDialog.vue";

const api = vi.hoisted(() => ({ templates: vi.fn(), saveMeaning: vi.fn(), rename: vi.fn() }));
vi.mock("@/api/module_qqbot/petpet", () => ({ PetpetAPI: api }));
vi.mock("@/hooks/core/useTableColumns", () => ({
  useTableColumns: (factory: () => unknown[]) => ({
    columns: computed(factory),
    columnChecks: ref([]),
  }),
}));
const SearchBar = defineComponent({
  props: ["modelValue", "items"],
  emits: ["search", "reset"],
  template: "<div />",
});
const Table = defineComponent({
  props: ["data", "pagination", "columns"],
  emits: ["pagination:current-change", "pagination:size-change"],
  setup(props, { slots }) {
    return () =>
      h(
        "div",
        props.data.map((row: any) =>
          h("section", [row.key, row.meaning, ...(slots.operation?.({ row }) || [])])
        )
      );
  },
});
const Header = defineComponent({
  props: ["columns", "showSearchBar", "loading"],
  emits: ["refresh"],
  template: '<div><slot name="left" /><button @click="$emit(\'refresh\')">刷新模板</button></div>',
});
const Dialog = {
  props: ["modelValue"],
  template: '<div v-if="modelValue"><slot /><slot name="footer" /></div>',
};
let wrapper: ReturnType<typeof mount>;
const rows = [
  {
    key: "roll",
    aliases: ["滚"],
    type: "GIF",
    meaning: "玩笑地推滚",
    usage: "熟人开玩笑时",
    tags: ["嫌弃"],
    avatar_count: 1,
    avatar_rule: "目标",
    avatar_roles: ["TO"],
    default_texts: [],
  },
  {
    key: "petpet",
    aliases: ["摸头"],
    type: "GIF",
    meaning: "摸头安慰",
    usage: "群友委屈时",
    tags: ["关心"],
    avatar_count: 1,
    avatar_rule: "目标",
    avatar_roles: ["TO"],
    default_texts: [],
  },
];
function response(items = rows) {
  return { data: { data: { templates: items, avatars: { from: "a", to: "b" } } } };
}
beforeEach(async () => {
  vi.clearAllMocks();
  api.templates.mockResolvedValue(response());
  api.saveMeaning.mockResolvedValue({});
  api.rename.mockResolvedValue({});
  wrapper = mount(PetpetPage, {
    global: {
      plugins: [ElementPlus],
      components: { FaSearchBar: SearchBar, FaTable: Table, FaTableHeader: Header },
      stubs: { PetpetTestDialog: true, ElDialog: Dialog },
      directives: { hasPerm: () => {} },
    },
  });
  await flushPromises();
});
afterEach(() => wrapper.unmount());
async function click(text: string) {
  await wrapper
    .findAll("button")
    .find((button) => button.text() === text)!
    .trigger("click");
  await flushPromises();
}

describe("Petpet 模板表格", () => {
  it("可修改模板标识和中文名称，保存后刷新模板及合成入口", async () => {
    await click("修改名称");
    const inputs = wrapper.findAll(".el-dialog input, input");
    await inputs[0]!.setValue("new_roll");
    await inputs[1]!.setValue("推一下，推推，推一下");
    api.templates.mockResolvedValueOnce(
      response([{ ...rows[0]!, key: "new_roll", aliases: ["推一下", "推推"] }, rows[1]!])
    );
    await click("保存名称");
    expect(api.rename).toHaveBeenCalledWith({
      template: "roll",
      key: "new_roll",
      aliases: ["推一下", "推推"],
    });
    expect(wrapper.findComponent(Table).props("data")[0].key).toBe("new_roll");
    await click("测试合成");
    expect(wrapper.findComponent(PetpetTestDialog).props("initialTemplate")).toBe("new_roll");
  });
  it("默认显示表格，行按钮打开对应模板的合成弹窗", async () => {
    expect(wrapper.findComponent(Table).props("data")).toHaveLength(2);
    expect(wrapper.findComponent(PetpetTestDialog).props("modelValue")).toBe(false);
    await click("测试合成");
    expect(wrapper.findComponent(PetpetTestDialog).props("modelValue")).toBe(true);
    expect(wrapper.findComponent(PetpetTestDialog).props("initialTemplate")).toBe("roll");
  });
  it("按含义和标签筛选，重置恢复列表", async () => {
    wrapper.findComponent(SearchBar).vm.$emit("search", { keyword: "关心" });
    await flushPromises();
    expect(
      wrapper
        .findComponent(Table)
        .props("data")
        .map((item: any) => item.key)
    ).toEqual(["petpet"]);
    wrapper.findComponent(SearchBar).vm.$emit("reset");
    await flushPromises();
    expect(wrapper.findComponent(Table).props("data")).toHaveLength(2);
  });
  it("保存含义后重新读取目录，更新表格和弹窗数据", async () => {
    await click("配置含义");
    await wrapper.find("textarea").setValue("  赶走瞌睡虫  ");
    api.templates.mockResolvedValueOnce(
      response([{ ...rows[0]!, meaning: "赶走瞌睡虫" }, rows[1]!])
    );
    await click("保存含义");
    expect(api.saveMeaning).toHaveBeenCalledWith({
      template: "roll",
      meaning: "赶走瞌睡虫",
      usage: "熟人开玩笑时",
      tags: ["嫌弃"],
    });
    expect(api.templates).toHaveBeenCalledTimes(2);
    expect(wrapper.findComponent(Table).props("data")[0].meaning).toBe("赶走瞌睡虫");
  });
});
