import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import * as Vue from "vue";
import ElementPlus, { ElCheckbox, ElCheckboxGroup, ElDialog, ElSwitch } from "element-plus";
import SteamPage from "@/views/module_qqbot/steam/index.vue";

const mocks = vi.hoisted(() => ({
  groupSubscriptions: vi.fn(),
  setGroupSubscription: vi.fn(),
  setAllGroupSubscriptions: vi.fn(),
  schedule: vi.fn(),
  saveSchedule: vi.fn(),
  pushNow: vi.fn(),
}));
vi.mock("@/api/module_qqbot/steam", () => ({ SteamAPI: mocks }));

const Table = Vue.defineComponent({
  name: "FaTable",
  props: ["data", "columns"],
  setup(props, { slots }) {
    return () =>
      Vue.h(
        "div",
        props.data.map((row: unknown) =>
          Vue.h(
            "div",
            props.columns.flatMap((column: { prop: string }) => slots[column.prop]?.({ row }) || [])
          )
        )
      );
  },
});

let wrapper: ReturnType<typeof mount>;
beforeEach(async () => {
  vi.clearAllMocks();
  for (const key of ["ref", "reactive", "computed", "onMounted"] as const)
    vi.stubGlobal(key, Vue[key]);
  vi.stubGlobal("useTableColumns", (columns: () => unknown) => ({
    columns: Vue.computed(columns),
    columnChecks: Vue.ref(columns()),
  }));
  mocks.groupSubscriptions.mockResolvedValue({
    data: {
      data: [
        {
          group_id: 10,
          group_name: "甲群",
          subscriptions: { giveaway: true, epic_giveaway: false, group_lows: true },
        },
        {
          group_id: 20,
          group_name: "乙群",
          subscriptions: { giveaway: false, epic_giveaway: true, group_lows: false },
        },
      ],
    },
  });
  mocks.setGroupSubscription.mockResolvedValue({});
  mocks.schedule.mockResolvedValue({
    data: {
      data: {
        current: { interval_minutes: 45, quiet_start: 22, quiet_end: 9 },
        defaults: { interval_minutes: 30, quiet_start: 23, quiet_end: 8 },
      },
    },
  });
  mocks.saveSchedule.mockResolvedValue({});
  mocks.pushNow.mockResolvedValue({ data: { data: { sent: 2, failed: 0 } } });
  wrapper = mount(SteamPage, {
    global: {
      plugins: [ElementPlus],
      components: { FaTable: Table },
      stubs: { teleport: true, FaTableHeader: { template: "<div><slot name='left' /></div>" } },
      directives: { hasPerm: () => {} },
    },
  });
  await flushPromises();
});
afterEach(() => {
  wrapper?.unmount();
  vi.unstubAllGlobals();
});

async function clickButton(label: string, inside = wrapper) {
  const button = inside.findAll("button").find((item) => item.text() === label);
  expect(button, label).toBeDefined();
  await button!.trigger("click");
  await flushPromises();
}

async function openDetails(label: string) {
  await wrapper.find('button[aria-label="查看 ' + label + ' 详情"]').trigger("click");
  await flushPromises();
}

describe("Steam 单页后台", () => {
  it("主表以推送项目为行，显示每项群数", () => {
    expect(wrapper.find('[role="tab"]').exists()).toBe(false);
    expect(wrapper.text()).toContain("立即推送");
    expect(wrapper.text()).not.toContain("推送记录");
    expect(wrapper.findAllComponents(ElSwitch)).toHaveLength(0);
    expect(wrapper.findComponent(Table).props("data")).toEqual([
      { value: "giveaway", label: "Steam 喜加一", enabledCount: 1, disabledCount: 1 },
      { value: "epic_giveaway", label: "Epic 喜加一", enabledCount: 1, disabledCount: 1 },
      { value: "group_lows", label: "小黑盒史低", enabledCount: 1, disabledCount: 1 },
    ]);
  });

  it("立即推送只提交勾选的类型和群", async () => {
    expect(wrapper.find('input[aria-label="搜索接收群"]').exists()).toBe(false);
    await clickButton("立即推送");
    const [selector, recipients] = wrapper.findAllComponents(ElCheckboxGroup);
    const kinds = ["giveaway", "epic_giveaway", "group_lows"];
    expect(selector!.findAllComponents(ElCheckbox).map((item) => item.props("value"))).toEqual(
      kinds
    );
    selector!.vm.$emit("update:modelValue", kinds);
    await recipients!.findAll('input[type="checkbox"]')[1]!.setValue(true);
    await Vue.nextTick();
    await clickButton("发送到所选群（1）");
    expect(mocks.pushNow).toHaveBeenCalledExactlyOnceWith(kinds, [20]);
    expect(mocks.setGroupSubscription).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain("推送完成 2 组");
  });

  it("详情批量开关仅修改当前类型，外层批量开关覆盖全部类型", async () => {
    const rows = [
      {
        group_id: 10,
        group_name: "甲群",
        subscriptions: { giveaway: true, epic_giveaway: false, group_lows: true },
      },
      {
        group_id: 20,
        group_name: "乙群",
        subscriptions: { giveaway: false, epic_giveaway: true, group_lows: false },
      },
    ];
    mocks.setAllGroupSubscriptions.mockImplementation(
      async (enabled: boolean, kind?: keyof (typeof rows)[0]["subscriptions"]) => {
        for (const row of rows) {
          if (kind) row.subscriptions[kind] = enabled;
          else
            row.subscriptions = { giveaway: enabled, epic_giveaway: enabled, group_lows: enabled };
        }
        return { data: { data: structuredClone(rows) } };
      }
    );
    await openDetails("Epic 喜加一");
    await wrapper.find('input[aria-label="搜索群"]').setValue("20");
    const dialog = wrapper.findAllComponents(ElDialog).find((item) => item.props("modelValue"))!;
    await clickButton("全部开启", dialog);
    expect(mocks.setAllGroupSubscriptions).toHaveBeenCalledExactlyOnceWith(true, "epic_giveaway");
    expect(
      wrapper
        .findComponent(Table)
        .props("data")
        .map((row: { enabledCount: number }) => row.enabledCount)
    ).toEqual([1, 2, 1]);
    await clickButton("全部关闭", dialog);
    expect(mocks.setAllGroupSubscriptions).toHaveBeenLastCalledWith(false, "epic_giveaway");
    expect(
      wrapper
        .findComponent(Table)
        .props("data")
        .map((row: { enabledCount: number }) => row.enabledCount)
    ).toEqual([1, 0, 1]);
    await clickButton("关闭", dialog);
    await clickButton("全部开启");
    expect(mocks.setAllGroupSubscriptions).toHaveBeenLastCalledWith(true, undefined);
    expect(
      wrapper
        .findComponent(Table)
        .props("data")
        .map((row: { enabledCount: number }) => row.enabledCount)
    ).toEqual([2, 2, 2]);
    await clickButton("全部关闭");
    expect(mocks.setAllGroupSubscriptions).toHaveBeenLastCalledWith(false, undefined);
    expect(
      wrapper
        .findComponent(Table)
        .props("data")
        .map((row: { enabledCount: number }) => row.enabledCount)
    ).toEqual([0, 0, 0]);
  });

  it("推送时间读取当前值，也可填入旧版默认值后保存", async () => {
    expect(wrapper.text()).toContain("每 45 分钟检查");
    await clickButton("推送时间设置");
    expect(wrapper.text()).toContain("有新内容才");
    expect(
      (wrapper.find('input[aria-label="自动检查间隔"]').element as HTMLInputElement).value
    ).toBe("45");
    await clickButton("填入默认值");
    expect(mocks.saveSchedule).not.toHaveBeenCalled();
    await clickButton("保存");
    expect(mocks.saveSchedule).toHaveBeenCalledExactlyOnceWith({
      interval_minutes: 30,
      quiet_start: 23,
      quiet_end: 8,
    });
    expect(wrapper.text()).toContain("每 30 分钟检查");
  });

  it("群订阅开关只更新该群的该类型，等待保存成功才变更", async () => {
    let finish!: () => void;
    mocks.setGroupSubscription.mockImplementationOnce(
      () =>
        new Promise<void>((resolve) => {
          finish = resolve;
        })
    );
    await openDetails("Epic 喜加一");
    const [epic, second] = wrapper.findAllComponents(ElSwitch);
    epic!.vm.$emit("change", true);
    await Vue.nextTick();
    expect(mocks.setGroupSubscription).toHaveBeenCalledExactlyOnceWith(10, "epic_giveaway", true);
    expect(epic!.props("loading")).toBe(true);
    expect(epic!.props("modelValue")).toBe(false);
    finish();
    await flushPromises();
    expect(epic!.props("modelValue")).toBe(true);
    expect(second!.props("modelValue")).toBe(true);
    expect(
      wrapper
        .findComponent(Table)
        .props("data")
        .map((row: { enabledCount: number }) => row.enabledCount)
    ).toEqual([1, 2, 1]);
  });

  it("详情支持按群号筛选开关列表", async () => {
    await openDetails("Steam 喜加一");
    await wrapper.find('input[aria-label="搜索群"]').setValue("20");
    expect(wrapper.findAllComponents(ElSwitch)).toHaveLength(1);
    expect(
      wrapper
        .findAllComponents(Table)[1]!
        .props("data")
        .map((row: { group_id: number }) => row.group_id)
    ).toEqual([20]);
  });
});
