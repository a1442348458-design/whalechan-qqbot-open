import { afterEach, expect, it, vi } from "vitest";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { computed, defineComponent, h, ref } from "vue";
import ElementPlus, { ElSelect } from "element-plus";
import EmojiPage from "@/views/module_qqbot/emoji/index.vue";

const api = vi.hoisted(() => ({ analyzeEmoji: vi.fn(), saveEmoji: vi.fn(), listEmojis: vi.fn() }));
const rows = [
  {
    file: "pending.png",
    meaning: "群友表情",
    tags: [],
    source: "collected",
    data_url: "data:image/png;base64,QQ==",
    status: "pending",
    enabled: true,
  },
  {
    file: "ready.png",
    meaning: "开心",
    tags: [],
    source: "upload",
    data_url: "data:image/png;base64,Qg==",
    status: "ready",
    enabled: true,
  },
];
vi.mock("@/api/module_qqbot/emoji", () => ({ default: api }));
vi.mock("@utils", () => ({
  renderTableOperationCell: (actions: any[]) =>
    h(
      "div",
      actions.map((action) => h("button", { onClick: action.run }, action.label))
    ),
}));
vi.mock("@/hooks/core/useTable", () => ({
  useTable: (options: any) => ({
    columns: computed(options.core.columnsFactory),
    columnChecks: ref([]),
    data: ref(rows),
    loading: ref(false),
    pagination: ref({}),
    getData: vi.fn(),
    replaceSearchParams: vi.fn(),
    resetSearchParams: vi.fn(),
    handleSizeChange: vi.fn(),
    handleCurrentChange: vi.fn(),
    refreshData: vi.fn(),
    refreshCreate: vi.fn(),
    refreshUpdate: vi.fn(),
    refreshRemove: vi.fn(),
  }),
}));
const Table = defineComponent({
  props: ["data", "columns"],
  setup(props, { slots }) {
    return () =>
      h(
        "div",
        props.data.map((row: any) =>
          h("section", [
            slots.status?.({ row }),
            props.columns.find((column: any) => column.prop === "operation").formatter(row),
          ])
        )
      );
  },
});
const Header = { template: '<div><slot name="left" /></div>' };
let wrapper: ReturnType<typeof mount>;
afterEach(() => {
  wrapper?.unmount();
  vi.clearAllMocks();
});
const details = {
  meaning: "反讽夸奖",
  tags: ["吐槽"],
  description: "角色冷笑",
  ocr: "你真棒",
  tone: "反讽",
  usage: "熟人互怼",
  avoid: "真诚夸奖",
  status: "pending",
  enabled: true,
  confidence: 0.6,
};

function setup() {
  api.analyzeEmoji.mockResolvedValue({ data: { data: details } });
  api.saveEmoji.mockResolvedValue({});
  wrapper = mount(EmojiPage, {
    global: {
      plugins: [ElementPlus],
      components: { FaTable: Table, FaTableHeader: Header, FaSearchBar: { template: "<div />" } },
      stubs: {
        ElDialog: {
          props: ["modelValue"],
          template:
            '<div v-if="modelValue" class="review-dialog"><slot /><slot name="footer" /></div>',
        },
      },
      directives: { hasPerm: {} },
    },
  });
}
async function click(text: string) {
  await wrapper
    .findAll("button")
    .find((button) => button.text() === text)!
    .trigger("click");
  await flushPromises();
}

it("显示待确认状态，识图后可以核对场景并确认或禁用", async () => {
  setup();
  expect(wrapper.text()).toContain("待确认");
  await click("识图");
  expect(api.analyzeEmoji).toHaveBeenCalledWith("pending.png");
  const dialog = wrapper.find(".review-dialog");
  expect(dialog.text()).toContain("60%");
  expect(
    dialog.findAll("textarea").map((field) => (field.element as HTMLTextAreaElement).value)
  ).toEqual(["角色冷笑", "你真棒", "熟人互怼", "真诚夸奖"]);
  // ElSelect 的组件类型让 findAllComponents 的返回类型退化成联合类型，这里显式收窄才能调用 props()
  (dialog.findAllComponents(ElSelect) as VueWrapper<any>[])
    .find((select) => !select.props("multiple"))!
    .vm.$emit("update:modelValue", "ready");
  await click("保存");
  expect(api.saveEmoji).toHaveBeenCalledWith(
    expect.objectContaining({
      file: "pending.png",
      status: "ready",
      tone: "反讽",
      usage: "熟人互怼",
      avoid: "真诚夸奖",
    })
  );
});
it("表格不显示收集说明和本页批量识别入口", async () => {
  setup();
  expect(wrapper.text()).not.toContain("补识别本页待确认图片");
  expect(wrapper.text()).not.toContain("只有用户明确");
});
