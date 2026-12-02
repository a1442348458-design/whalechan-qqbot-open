<template>
  <div class="fa-full-height">
    <FaSearchBar
      v-show="showSearchBar"
      ref="searchBarRef"
      v-model="searchForm"
      :items="subscriptionSearchItems"
      :rules="searchBarRules"
      :is-expand="false"
      :show-expand="true"
      :show-reset="true"
      :show-search="true"
      :disabled-search="false"
      :default-expanded="true"
      @search="handleSearchBarSearch"
      @reset="onResetSearch"
    />

    <ElCard class="fa-table-card" :style="{ 'margin-top': showSearchBar ? '12px' : '0' }">
      <FaTableHeader
        v-model:columns="columnChecks"
        v-model:showSearchBar="showSearchBar"
        :loading="loading"
        @refresh="refreshData"
      >
        <template #left>
          <div class="flex flex-wrap items-center gap-x-3 gap-y-2">
            <template v-if="activeReport">
              <ElButton link type="primary" @click="showReport()">返回订阅列表</ElButton>
              <h2 class="m-0 text-base font-semibold">{{ activeReport }} · 群订阅详情</h2>
            </template>
            <FaTableHeaderLeft
              :remove-ids="selectedIds"
              :perm-delete="[PERM_UPDATE]"
              :delete-loading="batchDeleting"
              @delete="handleBatchDelete"
            />
          </div>
        </template>
      </FaTableHeader>

      <FaTable
        ref="faTableRef"
        row-key="id"
        :loading="loading"
        :data="data"
        :columns="visibleColumns"
        :pagination="pagination"
        :empty-text="activeReport ? '没有匹配的群订阅' : '没有匹配的订阅'"
        @selection-change="handleSelectionChange"
        @pagination:size-change="handleSizeChange"
        @pagination:current-change="handleCurrentChange"
      >
        <template #content="{ row }">
          <ElButton
            v-if="isReportSummary(row)"
            link
            type="primary"
            @click="showReport(row.report_command)"
          >
            {{ row.report_command }}
          </ElButton>
          <template v-else>
            <div class="font-medium">#{{ row.command }} {{ row.args }}</div>
            <div v-if="row.name" class="text-xs text-gray-400">{{ row.name }}</div>
          </template>
        </template>

        <template #schedule="{ row }">
          <span v-if="isReportSummary(row)" class="text-gray-500">按群设置</span>
          <template v-else>
            <div>{{ row.schedule_text || row.cron }}</div>
            <div
              v-if="row.schedule_text && row.schedule_text !== row.cron"
              class="text-xs text-gray-400"
            >
              {{ row.cron }}
            </div>
          </template>
        </template>

        <template #target="{ row }">
          <template v-if="isReportSummary(row)">{{ row.group_count }} 个群</template>
          <template v-else-if="activeReport">
            <div v-if="groupNameMap[row.target_id]" class="font-medium">
              {{ groupNameMap[row.target_id] }}
            </div>
            <div class="text-xs text-gray-500">{{ row.target_id }}</div>
          </template>
          <template v-else>
            <ElTag
              :type="row.target_type === 'group' ? 'primary' : 'warning'"
              size="small"
              effect="plain"
            >
              {{ row.target_type === "group" ? "群聊" : "私聊" }}
            </ElTag>
            <span class="ml-1 text-xs text-gray-500">
              {{
                row.target_type === "group"
                  ? groupNameMap[row.target_id] || row.target_id
                  : row.target_id
              }}
            </span>
          </template>
        </template>

        <template #creator="{ row }">
          <span v-if="isReportSummary(row)" class="text-gray-400">—</span>
          <span v-else-if="Number(row.owner_user_id) === 0" class="text-xs text-gray-400"
            >系统自动</span
          >
          <span v-else>{{ row.owner_user_id }}</span>
        </template>

        <template #last_run="{ row }">
          <span v-if="isReportSummary(row)" class="text-gray-400">—</span>
          <template v-else-if="row.last_run_time">
            <div class="text-xs">{{ row.last_run_time }}</div>
            <ElTooltip :content="row.last_result || '—'" placement="top" :show-after="300">
              <div class="max-w-[200px] truncate text-xs text-gray-400">
                {{ row.last_result || "—" }}
              </div>
            </ElTooltip>
          </template>
          <span v-else class="text-xs text-gray-400">尚未执行</span>
        </template>

        <template #run_count="{ row }">{{ isReportSummary(row) ? "—" : row.run_count }}</template>

        <template #status="{ row }">
          <span v-if="isReportSummary(row)"
            >{{ row.enabled_count }}/{{ row.subscription_count }} 启用</span
          >
          <ElSwitch
            v-else
            :model-value="row.enabled"
            :disabled="!hasAuth(PERM_UPDATE)"
            :aria-label="`启停 ${row.command} · ${row.target_id}`"
            :loading="rowSwitching[row.id]"
            @change="(value) => handleToggleState(row, value === true)"
          />
        </template>

        <template #operation="{ row }">
          <ElButton
            v-if="isReportSummary(row)"
            link
            type="primary"
            @click="showReport(row.report_command)"
          >
            查看详情
          </ElButton>
          <div v-else class="flex flex-wrap items-center gap-x-3 gap-y-1">
            <ElButton v-hasPerm="PERM_UPDATE" link type="primary" @click="handleRun(row)"
              >立即执行</ElButton
            >
            <ElButton
              v-hasPerm="PERM_UPDATE"
              class="!ml-0"
              link
              type="danger"
              @click="deleteSubscriptionRow(row)"
            >
              删除
            </ElButton>
          </div>
        </template>
      </FaTable>
    </ElCard>
  </div>
</template>

<script setup lang="ts">
import { ElMessageBox } from "element-plus";
import { useWindowSize } from "@vueuse/core";
import SubscriptionAPI, {
  type QqBotSubscription,
  type QqBotSubscriptionOverviewRow,
  type QqBotSubscriptionQuery,
  type QqBotSubscriptionReportSummary,
  type SubscriptionReportCommand,
} from "@/api/module_qqbot/subscription";
import PluginAPI from "@/api/module_qqbot/plugin";
import type { SearchFormItem } from "@/components/forms/fa-search-bar/index.vue";
import type FaSearchBar from "@/components/forms/fa-search-bar/index.vue";
import { MOBILE_BREAKPOINT } from "@utils/constants/definitions";
import type { ColumnOption } from "@/types/component";

defineOptions({
  name: "QqBotSubscription",
  inheritAttrs: false,
});

const PERM_UPDATE = "module_qqbot:bot:update";
const { hasAuth } = useAuth();
const activeReport = ref<SubscriptionReportCommand>();

type SubscriptionSearchForm = {
  target_type?: QqBotSubscriptionQuery["target_type"];
  owner_user_id?: string;
  last_run_time?: string[];
  enabled?: boolean;
  command?: string;
  plugin?: string;
  target_id?: string;
  group_id?: string;
};

const showSearchBar = ref(true);
const searchBarRef = ref<InstanceType<typeof FaSearchBar> | null>(null);
const searchBarRules: Record<string, unknown> = {};

const searchForm = ref<SubscriptionSearchForm>({
  target_type: undefined,
  owner_user_id: undefined,
  last_run_time: undefined,
  enabled: undefined,
  command: undefined,
  plugin: undefined,
  target_id: undefined,
  group_id: undefined,
});

/** 插件筛选下拉选项（仅列出已加载且带命令的插件，作为订阅的「目标功能」） */
const pluginOptions = ref<{ label: string; value: string }[]>([]);

async function loadPluginOptions() {
  try {
    const { data: res } = await PluginAPI.getPlugins();
    pluginOptions.value = (res?.data ?? [])
      .filter((p) => p.loaded && p.enabled && p.commands.length > 0)
      .map((p) => ({ label: p.title, value: p.name }));
  } catch {
    pluginOptions.value = [];
  }
}

/** 群聊名称筛选下拉选项（机器人加入的群） */
const groupOptions = ref<{ label: string; value: string }[]>([]);

/** 群号 → 群名映射（表格「发送目标」列展示群名用） */
const groupNameMap = ref<Record<string, string>>({});

async function loadGroupOptions() {
  try {
    const { data: res } = await SubscriptionAPI.getGroups();
    const groups = res?.data ?? [];
    groupOptions.value = groups
      .filter((g) => g.group_name)
      .map((g) => ({ label: g.group_name, value: String(g.group_id) }));
    groupNameMap.value = Object.fromEntries(
      groups.filter((g) => g.group_name).map((g) => [String(g.group_id), g.group_name])
    );
  } catch {
    groupOptions.value = [];
    groupNameMap.value = {};
  }
}

onMounted(() => {
  loadPluginOptions();
  loadGroupOptions();
});

const subscriptionSearchItems = computed<SearchFormItem[]>(() => [
  {
    label: "发送目标",
    key: "target_type",
    type: "select",
    hidden: Boolean(activeReport.value),
    placeholder: "群聊 / 私聊",
    props: { clearable: true },
    span: 6,
    options: [
      { label: "群聊", value: "group" },
      { label: "私聊", value: "private" },
    ],
  },
  {
    label: "群聊名称",
    key: "group_id",
    type: "select",
    placeholder: "全部群聊",
    props: { clearable: true, filterable: true },
    span: 6,
    options: groupOptions.value,
  },
  {
    label: "创建者",
    key: "owner_user_id",
    type: "input",
    placeholder: "QQ号",
    props: { clearable: true },
    span: 6,
  },
  {
    label: "最近执行",
    key: "last_run_time",
    type: "datetimerange",
    span: 6,
    props: {
      style: { width: "100%" },
      type: "datetimerange",
      rangeSeparator: "至",
      startPlaceholder: "开始",
      endPlaceholder: "结束",
      valueFormat: "YYYY-MM-DD HH:mm:ss",
    },
  },
  {
    label: "状态",
    key: "enabled",
    type: "select",
    placeholder: "全部",
    props: { clearable: true },
    span: 6,
    options: [
      { label: "启用中", value: true },
      { label: "已停用", value: false },
    ],
  },
  {
    label: "插件",
    key: "plugin",
    type: "select",
    placeholder: "全部插件",
    props: { clearable: true },
    span: 6,
    options: pluginOptions.value,
  },
  {
    label: "命令",
    key: "command",
    type: "input",
    placeholder: "如 天气",
    props: { clearable: true },
    span: 6,
    expandOnly: true,
  },
  {
    label: activeReport.value ? "群号" : "目标ID",
    key: "target_id",
    type: "input",
    placeholder: activeReport.value ? "输入群号" : "群号 / QQ号",
    props: { clearable: true },
    span: 6,
    expandOnly: true,
  },
]);

function buildSubscriptionReplaceParams(u: SubscriptionSearchForm): QqBotSubscriptionQuery {
  return {
    report_command: activeReport.value,
    target_type: activeReport.value ? undefined : u.target_type,
    owner_user_id: u.owner_user_id ? Number(u.owner_user_id) : undefined,
    last_run_time:
      Array.isArray(u.last_run_time) && u.last_run_time.length === 2 ? u.last_run_time : undefined,
    enabled: u.enabled,
    command: u.command,
    plugin: u.plugin,
    // 群聊名称下拉优先（按群号过滤）；未选群名时回退到手输目标 ID
    target_id: u.group_id ? Number(u.group_id) : u.target_id ? Number(u.target_id) : undefined,
  };
}

const faTableRef = ref<{ elTableRef?: { clearSelection: () => void } } | null>(null);
const { selectedRows, selectedIds, batchDeleting, onTableSelectionChange } =
  useTableSelection<QqBotSubscription>();

function isReportSummary(row: QqBotSubscriptionOverviewRow): row is QqBotSubscriptionReportSummary {
  return "report_command" in row;
}

function handleSelectionChange(rows: QqBotSubscriptionOverviewRow[]) {
  onTableSelectionChange(rows.filter((row): row is QqBotSubscription => !isReportSummary(row)));
}

/** 行内开关 loading（按行 id 记录） */
const rowSwitching = reactive<Record<number, boolean>>({});

function loadSubscriptionPage(query: QqBotSubscriptionQuery) {
  return query.report_command
    ? SubscriptionAPI.listSubscriptions(query)
    : SubscriptionAPI.listOverview(query);
}

const {
  columns,
  columnChecks,
  data,
  loading,
  pagination,
  searchParams,
  clearData,
  getData,
  replaceSearchParams,
  handleSizeChange,
  handleCurrentChange,
  refreshData,
  refreshUpdate,
  refreshRemove,
} = useTable({
  core: {
    apiFn: loadSubscriptionPage,
    apiParams: { page_no: 1, page_size: 10 },
    columnsFactory: (): ColumnOption<QqBotSubscriptionOverviewRow>[] => [
      {
        type: "selection",
        width: 48,
        fixed: "left",
        selectable: (row: QqBotSubscriptionOverviewRow) => !isReportSummary(row),
      },
      { type: "globalIndex", width: 56, label: "序号" },
      {
        prop: "name",
        label: "订阅内容",
        minWidth: 180,
        showOverflowTooltip: true,
        useSlot: true,
        slotName: "content",
      },
      {
        prop: "schedule_text",
        label: "定时",
        minWidth: 150,
        useSlot: true,
        slotName: "schedule",
      },
      {
        prop: "target_id",
        label: "发送目标",
        minWidth: 130,
        useSlot: true,
        slotName: "target",
      },
      {
        prop: "owner_user_id",
        label: "创建者",
        minWidth: 110,
        useSlot: true,
        slotName: "creator",
      },
      {
        prop: "last_run_time",
        label: "最近执行",
        minWidth: 200,
        useSlot: true,
        slotName: "last_run",
      },
      {
        prop: "run_count",
        label: "次数",
        width: 70,
        align: "center",
        useSlot: true,
      },
      {
        prop: "enabled",
        label: "状态",
        minWidth: 100,
        align: "center",
        useSlot: true,
        slotName: "status",
      },
      {
        prop: "operation",
        label: "操作",
        width: 130,
        fixed: "right",
        useSlot: true,
      },
    ],
  },
});

const { width: viewportWidth } = useWindowSize();
const visibleColumns = computed(() =>
  (columns?.value ?? []).map((column) =>
    column.prop === "operation" && viewportWidth.value < MOBILE_BREAKPOINT
      ? { ...column, fixed: false }
      : column
  )
);

// ============ 查询 ============

async function showReport(report?: SubscriptionReportCommand) {
  faTableRef.value?.elTableRef?.clearSelection();
  clearData();
  activeReport.value = report;
  replaceSearchParams({ ...searchParams, page_no: 1, report_command: report });
  await getData();
}

async function handleSearchBarSearch(params: SubscriptionSearchForm) {
  await searchBarRef.value?.validate?.();
  replaceSearchParams(buildSubscriptionReplaceParams(params));
  await getData();
}

async function onResetSearch() {
  searchForm.value = {
    target_type: undefined,
    owner_user_id: undefined,
    last_run_time: undefined,
    enabled: undefined,
    command: undefined,
    plugin: undefined,
    target_id: undefined,
    group_id: undefined,
  };
  replaceSearchParams({ report_command: activeReport.value });
  await getData();
}

// ============ 行操作（成功/失败提示由请求拦截器统一处理） ============

async function handleToggleState(row: QqBotSubscription, value: boolean) {
  rowSwitching[row.id] = true;
  try {
    await SubscriptionAPI.updateSubscriptionState(row.id, value);
    row.enabled = value;
    if (searchParams.enabled !== undefined) await refreshRemove();
  } catch {
    // 失败保持原状
  } finally {
    rowSwitching[row.id] = false;
  }
}

async function handleRun(row: QqBotSubscription) {
  try {
    const result = (await SubscriptionAPI.runSubscription(row.id)).data?.data;
    if (result?.ok) {
      await ElMessageBox.alert(result.reply || "（执行完成，无输出）", "✅ 执行成功", {
        confirmButtonText: "关闭",
      });
    } else {
      await ElMessageBox.alert(result?.error || "未知错误", "❌ 执行失败", {
        type: "error",
        confirmButtonText: "关闭",
      });
    }
  } finally {
    await refreshUpdate();
  }
}

async function deleteSubscriptionRow(row: QqBotSubscription) {
  try {
    await confirmDelete(`确定删除订阅「#${row.command} ${row.args}」吗？`);
  } catch {
    return;
  }
  await SubscriptionAPI.deleteSubscriptions([row.id]);
  faTableRef.value?.elTableRef?.clearSelection();
  await refreshRemove();
}

async function handleBatchDelete() {
  const ids = selectedIds.value;
  if (!ids.length) return;
  try {
    await confirmBatchDelete(
      ids.length,
      selectedRows.value.map((r) => `#${r.command} ${r.args}`)
    );
  } catch {
    return;
  }
  batchDeleting.value = true;
  try {
    await SubscriptionAPI.deleteSubscriptions(ids);
    faTableRef.value?.elTableRef?.clearSelection();
    await refreshRemove();
  } finally {
    batchDeleting.value = false;
  }
}
</script>
