import { flushPromises, mount } from "@vue/test-utils";
import ElementPlus from "element-plus";
import { expect, it, vi } from "vitest";
import { computed, defineComponent, h, onMounted, reactive, ref } from "vue";
import { useTable } from "@/hooks/core/useTable";
import { useTableSelection } from "@/hooks/core/useTableSelection";
import SubscriptionPage from "@/views/module_qqbot/subscription/index.vue";

const api = vi.hoisted(() => ({
  listOverview: vi.fn(),
  listSubscriptions: vi.fn(),
  getGroups: vi.fn(),
}));
vi.mock("@/api/module_qqbot/subscription", () => ({ default: api }));
vi.mock("@/api/module_qqbot/plugin", () => ({
  default: { getPlugins: async () => ({ data: {} }) },
}));
vi.mock("@utils", () => import("@/utils/table"));
vi.mock("@/utils/checkPerm", () => ({ checkPerm: () => true }));
vi.mock("@/hooks/core/useTableColumns", () => ({
  useTableColumns: (factory: () => unknown[]) => ({
    columns: computed(factory),
    columnChecks: ref([]),
  }),
}));

const Table = defineComponent({
  props: ["data", "columns"],
  emits: ["pagination:current-change"],
  setup(props, { slots }) {
    return () =>
      h(
        "div",
        props.data.map((row: { id: string | number }) =>
          h(
            "section",
            { key: row.id },
            props.columns.flatMap(
              (column: { prop: string; slotName?: string }) =>
                slots[column.slotName || column.prop]?.({ row }) ?? []
            )
          )
        )
      );
  },
});

function page(items: unknown[], pageNo = 1, total = items.length) {
  return {
    data: { data: { items, page_no: pageNo, page_size: 10, total, has_next: pageNo * 10 < total } },
  };
}

it("先显示报表汇总，点开后分页显示群订阅时间，返回时恢复总览", async () => {
  for (const [key, value] of Object.entries({
    computed,
    onMounted,
    reactive,
    ref,
    useTable,
    useTableSelection,
  })) {
    vi.stubGlobal(key, value);
  }
  vi.stubGlobal("useAuth", () => ({ hasAuth: () => true }));
  api.getGroups.mockResolvedValue({ data: { data: [{ group_id: 42, group_name: "测试群" }] } });
  api.listOverview.mockResolvedValue(
    page([
      {
        id: "report:日报",
        report_command: "日报",
        group_count: 2,
        subscription_count: 2,
        enabled_count: 1,
      },
      {
        id: "report:周报",
        report_command: "周报",
        group_count: 1,
        subscription_count: 1,
        enabled_count: 1,
      },
    ])
  );
  const subscription = {
    id: 1,
    command: "日报",
    target_id: 42,
    target_type: "group",
    enabled: true,
    schedule_text: "每天 08:30",
  };
  api.listSubscriptions.mockImplementation(({ page_no }) =>
    Promise.resolve(
      page(
        [
          page_no === 1
            ? subscription
            : { ...subscription, id: 2, target_id: 43, schedule_text: "每天 22:00" },
        ],
        page_no,
        11
      )
    )
  );

  const wrapper = mount(SubscriptionPage, {
    global: {
      plugins: [ElementPlus],
      components: {
        FaTable: Table,
        FaTableHeader: { template: '<div><slot name="left" /></div>' },
        FaTableHeaderLeft: { template: "<div />" },
        FaSearchBar: { template: "<div />" },
      },
      directives: { hasPerm: () => {} },
    },
  });
  async function click(label: string) {
    const button = wrapper.findAll("button").find((item) => item.text() === label);
    expect(button).toBeDefined();
    await button!.trigger("click");
    await flushPromises();
  }

  try {
    await flushPromises();
    expect(wrapper.findAll("section")).toHaveLength(2);
    expect(wrapper.text()).toContain("2 个群");
    expect(api.listSubscriptions).not.toHaveBeenCalled();

    await click("日报");
    expect(api.listSubscriptions).toHaveBeenLastCalledWith(
      expect.objectContaining({ report_command: "日报", page_no: 1 })
    );
    expect(wrapper.text()).toContain("测试群");
    expect(wrapper.text()).toContain("42");
    expect(wrapper.text()).toContain("每天 08:30");
    expect(wrapper.text()).toContain("立即执行");

    wrapper.findComponent(Table).vm.$emit("pagination:current-change", 2);
    await flushPromises();
    expect(api.listSubscriptions).toHaveBeenLastCalledWith(
      expect.objectContaining({ report_command: "日报", page_no: 2 })
    );
    expect(wrapper.text()).toContain("每天 22:00");

    await click("返回订阅列表");
    expect(wrapper.findAll("section")).toHaveLength(2);
    expect(wrapper.text()).toContain("周报");
    expect(wrapper.text()).not.toContain("每天 22:00");
  } finally {
    wrapper.unmount();
    vi.unstubAllGlobals();
  }
});
