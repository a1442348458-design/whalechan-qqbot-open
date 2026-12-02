<!-- QQ 机器人插件列表：筛选（关键字/状态/作为工具）+ 开关（启用/作为工具）+ 热重载/卸载 -->
<template>
  <div class="fa-full-height">
    <FaSearchBar
      v-show="showSearchBar"
      ref="searchBarRef"
      v-model="searchForm"
      :items="pluginSearchItems"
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
        @refresh="loadPlugins"
      >
        <template #left>
          <div class="flex items-center gap-3">
            <ElButton
              type="primary"
              :icon="RefreshRight"
              :loading="reloadingAll"
              @click="handleReloadAll"
            >
              热重载全部插件
            </ElButton>
            <span class="text-xs text-gray-400">
              共 {{ plugins.length }} 个插件，筛选后 {{ filteredPlugins.length }} 个 ｜
              已卸载的插件仍会列出，可点「加载」恢复
            </span>
          </div>
        </template>
      </FaTableHeader>

      <FaTable row-key="name" :loading="loading" :data="filteredPlugins" :columns="columns">
        <template #plugin_info="{ row }">
          <div class="font-medium">
            {{ row.title || row.name }}
            <span class="ml-1 text-xs text-gray-400">v{{ row.version }}</span>
            <span v-if="row.author" class="ml-1 text-xs text-gray-400">by {{ row.author }}</span>
          </div>
          <div class="text-xs text-gray-400">{{ row.description || "（无描述）" }}</div>
        </template>

        <template #commands="{ row }">
          <template v-if="row.commands.length">
            <ElTooltip
              v-for="cmd in row.commands"
              :key="cmd.name"
              :content="commandTip(cmd)"
              placement="top"
              :show-after="300"
            >
              <ElTag size="small" class="mr-1 mb-1" effect="plain">#{{ cmd.name }}</ElTag>
            </ElTooltip>
          </template>
          <span v-else class="text-xs text-gray-400">—</span>
        </template>

        <template #tools="{ row }">
          <template v-if="row.tools.length">
            <ElTooltip
              v-for="tool in row.tools"
              :key="tool.name"
              :content="tool.description || tool.name"
              placement="top"
              :show-after="300"
            >
              <ElTag size="small" type="success" effect="plain" class="mr-1 mb-1">
                {{ tool.name }}
              </ElTag>
            </ElTooltip>
          </template>
          <span v-else class="text-xs text-gray-400">—</span>
        </template>

        <template #enabled="{ row }">
          <ElTooltip
            v-if="!row.loaded"
            content="插件已卸载（目录仍在），点「加载」即可恢复运行"
            placement="top"
          >
            <ElTag type="info" size="small">已卸载</ElTag>
          </ElTooltip>
          <ElTooltip v-else content="停用后：不响应 #命令，也不作为 AI 工具" placement="top">
            <span>
              <ElSwitch
                :model-value="row.enabled"
                :loading="rowSwitchingEnabled[row.name]"
                @change="(val: any) => handleToggleEnabled(row, Boolean(val))"
              />
            </span>
          </ElTooltip>
        </template>

        <template #as_tool="{ row }">
          <ElTooltip
            v-if="!row.loaded"
            content="插件已卸载，点「加载」恢复后可配置"
            placement="top"
          >
            <span class="text-xs text-gray-400">—</span>
          </ElTooltip>
          <ElTooltip v-else :content="toolSwitchTip(row)" placement="top">
            <span>
              <ElSwitch
                :model-value="row.as_tool"
                :disabled="!row.tools.length"
                :loading="rowSwitchingTool[row.name]"
                @change="(val: any) => handleToggleAsTool(row, Boolean(val))"
              />
            </span>
          </ElTooltip>
        </template>

        <template #scope_mode="{ row }">
          <ElTooltip
            :content="
              row.scope_mode === 'whitelist'
                ? '白名单：仅名单内的群/人可使用'
                : '黑名单：名单内的群/人不允许使用（默认）'
            "
            placement="top"
          >
            <ElTag
              :type="row.scope_mode === 'whitelist' ? 'warning' : 'info'"
              size="small"
              effect="plain"
            >
              {{ row.scope_mode === "whitelist" ? "白名单" : "黑名单" }}
            </ElTag>
          </ElTooltip>
        </template>

        <template #operation="{ row }">
          <template v-if="!row.loaded">
            <ElButton
              v-hasPerm="PERM_UPDATE"
              link
              type="primary"
              size="small"
              @click="handleReloadOne(row)"
              >加载</ElButton
            >
            <ElButton
              v-hasPerm="PERM_UPDATE"
              link
              type="warning"
              size="small"
              @click="openAccessDialog(row)"
              >名单</ElButton
            >
          </template>
          <template v-else>
            <ElButton
              v-hasPerm="PERM_UPDATE"
              link
              type="primary"
              size="small"
              @click="handleReloadOne(row)"
              >重载</ElButton
            >
            <ElButton
              v-hasPerm="PERM_UPDATE"
              link
              type="warning"
              size="small"
              @click="openAccessDialog(row)"
              >名单</ElButton
            >
            <ElButton
              v-hasPerm="PERM_UPDATE"
              link
              type="danger"
              size="small"
              @click="handleUnload(row)"
              >卸载</ElButton
            >
          </template>
        </template>
      </FaTable>
    </ElCard>

    <!-- 插件访问名单弹窗 -->
    <PluginAccessDialog
      v-model="accessDialogVisible"
      :plugin="accessPlugin"
      @changed="handleAccessModeChanged"
    />
  </div>
</template>

<script setup lang="ts">
import { ElMessageBox } from "element-plus";
import { RefreshRight } from "@element-plus/icons-vue";
import PluginAPI, { type QqBotPlugin, type QqBotPluginCommand } from "@/api/module_qqbot/plugin";
import type { SearchFormItem } from "@/components/forms/fa-search-bar/index.vue";
import type FaSearchBar from "@/components/forms/fa-search-bar/index.vue";
import type { ColumnOption } from "@/types/component";
import PluginAccessDialog from "./components/PluginAccessDialog.vue";

defineOptions({
  name: "QqBotPluginList",
  inheritAttrs: false,
});

const PERM_UPDATE = "module_qqbot:bot:update";

type PluginRow = QqBotPlugin;
type PluginSearchForm = { keyword?: string; enabled?: boolean; as_tool?: boolean };

const loading = ref(false);
const reloadingAll = ref(false);
const plugins = ref<PluginRow[]>([]);

/** 搜索栏 */
const showSearchBar = ref(true);
const searchBarRef = ref<InstanceType<typeof FaSearchBar> | null>(null);
const searchBarRules: Record<string, unknown> = {};
const searchForm = ref<PluginSearchForm>({});
const appliedFilter = ref<PluginSearchForm>({ keyword: "" });

/** 行内开关 loading（插件名 -> 状态） */
const rowSwitchingEnabled = reactive<Record<string, boolean>>({});
const rowSwitchingTool = reactive<Record<string, boolean>>({});

/** 访问名单弹窗（黑/白名单 + 群/人管理） */
const accessDialogVisible = ref(false);
const accessPlugin = ref<PluginRow | null>(null);

function openAccessDialog(row: PluginRow) {
  accessPlugin.value = row;
  accessDialogVisible.value = true;
}

function handleAccessModeChanged(mode: "blacklist" | "whitelist") {
  if (accessPlugin.value) {
    accessPlugin.value.scope_mode = mode; // 同步列表行的模式标签
  }
}

const pluginSearchItems = computed<SearchFormItem[]>(() => [
  {
    label: "关键字",
    key: "keyword",
    type: "input",
    placeholder: "插件名 / 标题 / 描述",
    clearable: true,
    span: 6,
  },
  {
    label: "状态",
    key: "enabled",
    type: "select",
    placeholder: "全部",
    clearable: true,
    span: 6,
    options: [
      { label: "已启用", value: true },
      { label: "已停用", value: false },
    ],
  },
  {
    label: "作为工具",
    key: "as_tool",
    type: "select",
    placeholder: "全部",
    clearable: true,
    span: 6,
    options: [
      { label: "已开启", value: true },
      { label: "已关闭", value: false },
    ],
  },
]);

const filteredPlugins = computed(() => {
  const keyword = (appliedFilter.value.keyword ?? "").trim().toLowerCase();
  return plugins.value.filter((row) => {
    if (keyword) {
      const haystack = `${row.name} ${row.title} ${row.description} ${row.author}`.toLowerCase();
      if (!haystack.includes(keyword)) return false;
    }
    if (
      typeof appliedFilter.value.enabled === "boolean" &&
      row.enabled !== appliedFilter.value.enabled
    )
      return false;
    if (
      typeof appliedFilter.value.as_tool === "boolean" &&
      row.as_tool !== appliedFilter.value.as_tool
    )
      return false;
    return true;
  });
});

const { columns, columnChecks } = useTableColumns<PluginRow>(
  () =>
    [
      {
        prop: "name",
        label: "插件",
        minWidth: 260,
        useSlot: true,
        slotName: "plugin_info",
      },
      {
        prop: "source_dir",
        label: "来源目录",
        minWidth: 200,
        showOverflowTooltip: true,
        visible: false,
      },
      {
        prop: "commands",
        label: "命令",
        minWidth: 140,
        useSlot: true,
        slotName: "commands",
      },
      {
        prop: "tools",
        label: "AI 工具",
        minWidth: 150,
        useSlot: true,
        slotName: "tools",
      },
      {
        prop: "enabled",
        label: "启用",
        width: 80,
        align: "center",
        useSlot: true,
        slotName: "enabled",
      },
      {
        prop: "as_tool",
        label: "作为工具",
        width: 96,
        align: "center",
        useSlot: true,
        slotName: "as_tool",
      },
      {
        prop: "scope_mode",
        label: "名单",
        width: 96,
        align: "center",
        useSlot: true,
        slotName: "scope_mode",
      },
      {
        prop: "operation",
        label: "操作",
        width: 180,
        fixed: "right",
        align: "center",
        useSlot: true,
        slotName: "operation",
      },
    ] satisfies ColumnOption<PluginRow>[]
);

// ============ 数据加载 ============

async function loadPlugins() {
  loading.value = true;
  try {
    const res = await PluginAPI.getPlugins();
    plugins.value = (res.data?.data || []) as PluginRow[];
  } finally {
    loading.value = false;
  }
}

// ============ 查询（本地过滤） ============

function handleSearchBarSearch(params: PluginSearchForm) {
  appliedFilter.value = {
    keyword: params.keyword ?? "",
    enabled: params.enabled,
    as_tool: params.as_tool,
  };
}

function onResetSearch() {
  searchForm.value = {};
  appliedFilter.value = { keyword: "" };
}

// ============ 操作（成功/失败提示由请求拦截器统一处理） ============

function commandTip(cmd: QqBotPluginCommand): string {
  const usage = cmd.usage || `#${cmd.name}`;
  return cmd.help ? `${usage}（${cmd.help}）` : usage;
}

function toolSwitchTip(row: PluginRow): string {
  if (!row.tools.length) return "该插件未定义 AI 工具（@ai_tool），无法开启";
  return row.as_tool
    ? "AI 可在对话中调用该插件的工具（点击关闭）"
    : "允许 AI 在对话中调用该插件的工具";
}

async function handleToggleEnabled(row: PluginRow, value: boolean) {
  rowSwitchingEnabled[row.name] = true;
  try {
    await PluginAPI.updatePluginState(row.name, { enabled: value });
    row.enabled = value;
  } catch {
    // 失败保持原状
  } finally {
    rowSwitchingEnabled[row.name] = false;
  }
}

async function handleToggleAsTool(row: PluginRow, value: boolean) {
  rowSwitchingTool[row.name] = true;
  try {
    await PluginAPI.updatePluginState(row.name, { as_tool: value });
    row.as_tool = value;
  } catch {
    // 失败保持原状
  } finally {
    rowSwitchingTool[row.name] = false;
  }
}

async function handleReloadAll() {
  reloadingAll.value = true;
  try {
    await PluginAPI.reloadAllPlugins();
    await loadPlugins();
  } finally {
    reloadingAll.value = false;
  }
}

async function handleReloadOne(row: PluginRow) {
  await PluginAPI.reloadPlugin(row.name);
  await loadPlugins();
}

async function handleUnload(row: PluginRow) {
  try {
    await ElMessageBox.confirm(
      `确定从运行时卸载插件「${row.title || row.name}」吗？\n（插件目录不受影响，重载或重启服务后会重新加载）`,
      "卸载插件",
      { type: "warning", confirmButtonText: "卸载", cancelButtonText: "取消" }
    );
  } catch {
    return;
  }
  await PluginAPI.unloadPlugin(row.name);
  await loadPlugins();
}

onMounted(loadPlugins);
</script>
