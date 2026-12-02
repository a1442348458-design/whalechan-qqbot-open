<!-- 插件访问名单弹窗：黑/白名单模式切换（非黑即白，默认黑名单）+ 群/人分开管理（搜索筛选、添加、删除） -->
<template>
  <FaDialog
    v-model="dialogVisible"
    :title="`插件名单${plugin ? ` — ${plugin.title || plugin.name}` : ''}`"
    width="760px"
    form-mode="detail"
    @opened="handleOpened"
  >
    <!-- 模式切换 -->
    <div class="flex flex-wrap items-center gap-x-3 gap-y-1">
      <span class="text-sm">名单模式：</span>
      <ElRadioGroup :model-value="currentMode" :disabled="modeLoading" @change="handleModeChange">
        <ElRadioButton value="blacklist">黑名单</ElRadioButton>
        <ElRadioButton value="whitelist">白名单</ElRadioButton>
      </ElRadioGroup>
      <span v-if="currentMode === 'whitelist'" class="text-xs text-orange-500">
        ⚠ 仅名单内的群/人可使用该插件（名单为空时所有人不可用）
      </span>
      <span v-else class="text-xs text-gray-400">名单内的群/人不允许使用该插件（默认模式）</span>
    </div>

    <!-- 群 / 人 分开展示与管理 -->
    <ElTabs v-model="activeTab" class="mt-2">
      <ElTabPane v-for="tab in tabs" :key="tab.type" :label="tab.label" :name="tab.type">
        <div class="flex flex-wrap items-center gap-2">
          <ElInput v-model="tab.search" :placeholder="tab.type === 'group' ? '搜索群号' : '搜索QQ号'" clearable class="!w-40" />
          <ElInput
            v-model="tab.addValue"
            :placeholder="tab.type === 'group' ? '输入要拉入名单的群号' : '输入要拉入名单的QQ号'"
            clearable
            class="!w-52"
            @keyup.enter="handleAdd(tab)"
          />
          <ElButton type="primary" :loading="tab.adding" :disabled="!tab.addValue.trim()" @click="handleAdd(tab)">添加</ElButton>
          <span class="text-xs text-gray-400">共 {{ tab.rows.length }} 条，筛选后 {{ filteredRows(tab).length }} 条</span>
        </div>

        <FaTable
          class="mt-2"
          row-key="id"
          :loading="loading"
          :data="filteredRows(tab)"
          :columns="columns"
          :empty-text="tab.type === 'group' ? '暂无群名单，添加后即时生效' : '暂无人名单，添加后即时生效'"
          :pagination="undefined"
        />
      </ElTabPane>
    </ElTabs>
  </FaDialog>
</template>

<script setup lang="ts">
import { ElMessage } from "element-plus";
import AccessAPI, { type QqBotAccessRule } from "@/api/module_qqbot/access";
import PluginAPI, { type QqBotPlugin } from "@/api/module_qqbot/plugin";
import { renderTableOperationCell, type TableOperationAction } from "@utils";
import type { ColumnOption } from "@/types/component";

defineOptions({
  name: "PluginAccessDialog",
  inheritAttrs: false,
});

const PERM_UPDATE = "module_qqbot:bot:update";

interface TabState {
  type: "group" | "private";
  label: string;
  search: string;
  addValue: string;
  adding: boolean;
  rows: QqBotAccessRule[];
}

const props = defineProps<{
  modelValue: boolean;
  plugin: QqBotPlugin | null;
}>();

const emit = defineEmits<{
  "update:modelValue": [value: boolean];
  /** 名单模式变更（父级用于同步行数据展示） */
  changed: [mode: "blacklist" | "whitelist"];
}>();

const dialogVisible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit("update:modelValue", value),
});

const loading = ref(false);
const modeLoading = ref(false);
const activeTab = ref<"group" | "private">("group");
const currentMode = ref<"blacklist" | "whitelist">("blacklist");

const tabs = reactive<TabState[]>([
  { type: "group", label: "群", search: "", addValue: "", adding: false, rows: [] },
  { type: "private", label: "人", search: "", addValue: "", adding: false, rows: [] },
]);

const columns: ColumnOption<QqBotAccessRule>[] = [
  { prop: "target_id", label: "群号 / QQ号", minWidth: 180, showOverflowTooltip: true },
  { prop: "created_time", label: "添加时间", width: 180, showOverflowTooltip: true },
  {
    prop: "operation",
    label: "操作",
    width: 90,
    align: "center",
    formatter: (row: QqBotAccessRule) => formatAccessOperationCell(row),
  },
];

// ============ 加载 ============

/** 每页拉取数量：后端分页上限为 100，超过会被 422 拒绝 */
const RULES_PAGE_SIZE = 100;

async function handleOpened() {
  if (!props.plugin) return;
  currentMode.value = props.plugin.scope_mode || "blacklist";
  activeTab.value = "group";
  await loadRules();
}

async function loadRules() {
  if (!props.plugin) return;
  loading.value = true;
  try {
    // 分页累加拉取：单页上限 100，名单较多时循环取完（弹窗内展示该插件的全部名单）
    const items: QqBotAccessRule[] = [];
    let pageNo = 1;
    for (;;) {
      const res = await AccessAPI.listAccessRules({
        scope: "plugin",
        plugin_name: props.plugin.name,
        page_no: pageNo,
        page_size: RULES_PAGE_SIZE,
      });
      const data = res.data?.data;
      const pageItems = (data?.items || []) as QqBotAccessRule[];
      items.push(...pageItems);
      const total = data?.total ?? items.length;
      if (pageItems.length === 0 || items.length >= total) break;
      pageNo += 1;
    }
    for (const tab of tabs) {
      tab.rows = items.filter(item => item.target_type === tab.type);
      tab.search = "";
      tab.addValue = "";
    }
  } finally {
    loading.value = false;
  }
}

function filteredRows(tab: TabState): QqBotAccessRule[] {
  const keyword = tab.search.trim();
  if (!keyword) return tab.rows;
  return tab.rows.filter(row => String(row.target_id).includes(keyword));
}

// ============ 模式切换（非黑即白） ============

async function handleModeChange(value: string | number | boolean | undefined) {
  if (!props.plugin || (value !== "blacklist" && value !== "whitelist")) return;
  if (value === currentMode.value) return;
  modeLoading.value = true;
  try {
    await PluginAPI.updatePluginState(props.plugin.name, { scope_mode: value });
    currentMode.value = value;
    emit("changed", value);
  } finally {
    modeLoading.value = false;
  }
}

// ============ 添加 / 删除（成功/失败提示由请求拦截器统一处理） ============

async function handleAdd(tab: TabState) {
  const raw = tab.addValue.trim();
  if (!raw) return;
  if (!/^\d+$/.test(raw)) {
    ElMessage.warning(tab.type === "group" ? "群号必须是数字" : "QQ号必须是数字");
    return;
  }
  tab.adding = true;
  try {
    await AccessAPI.createAccessRule({
      scope: "plugin",
      plugin_name: props.plugin?.name ?? "",
      target_type: tab.type,
      target_id: Number(raw),
    });
    tab.addValue = "";
    await loadRules();
  } finally {
    tab.adding = false;
  }
}

async function handleDelete(row: QqBotAccessRule) {
  try {
    await confirmDelete(`确定将「${row.target_id}」移出该插件的名单吗？`);
  } catch {
    return;
  }
  await AccessAPI.deleteAccessRules([row.id]);
  await loadRules();
}

function formatAccessOperationCell(row: QqBotAccessRule) {
  const actions: TableOperationAction[] = [
    {
      key: "delete",
      label: "移出名单",
      artType: "delete",
      perm: PERM_UPDATE,
      run: () => {
        void handleDelete(row);
      },
    },
  ];
  return renderTableOperationCell(actions, {
    wrapperClass: "inline-flex flex-wrap items-center justify-end gap-1",
  });
}
</script>
