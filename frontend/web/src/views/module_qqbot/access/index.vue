<!-- 系统黑名单：命中的群/人所有消息都不处理（全局生效，不再区分插件） -->
<template>
  <div class="fa-full-height">
    <ElTabs v-model="activeTab" class="blacklist-tabs" @tab-change="handleTabChange">
      <ElTabPane label="群黑名单" name="group" />
      <ElTabPane label="人黑名单" name="private" />
    </ElTabs>

    <FaSearchBar
      v-show="showSearchBar"
      ref="searchBarRef"
      v-model="searchForm"
      :items="searchItems"
      :is-expand="false"
      :show-reset="true"
      :show-search="true"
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
          <FaTableHeaderLeft
            :remove-ids="selectedIds"
            :perm-create="[PERM_UPDATE]"
            :perm-delete="[PERM_UPDATE]"
            :delete-loading="batchDeleting"
            @add="openAddDialog"
            @delete="handleBatchDelete"
          />
        </template>
      </FaTableHeader>

      <FaTable
        ref="faTableRef"
        row-key="id"
        :loading="loading"
        :data="data"
        :columns="columns"
        :pagination="pagination"
        @selection-change="onTableSelectionChange"
        @pagination:size-change="handleSizeChange"
        @pagination:current-change="handleCurrentChange"
      >
        <template #target="{ row }">
          <ElTag
            :type="row.target_type === 'group' ? 'primary' : 'warning'"
            size="small"
            effect="plain"
          >
            {{ row.target_type === "group" ? "群" : "人" }}
          </ElTag>
          <span class="ml-1 font-medium">{{ row.target_id }}</span>
        </template>
      </FaTable>
    </ElCard>

    <!-- 添加对话框 -->
    <FaDialog
      v-model="addDialogVisible"
      title="添加到系统黑名单"
      width="560px"
      form-mode="create"
      :confirm-loading="submitLoading"
      @cancel="addDialogVisible = false"
      @close="addDialogVisible = false"
      @confirm="handleSubmit"
    >
      <FaForm
        :key="formRenderKey"
        ref="dataFormRef"
        v-model="formData"
        :items="dialogFormItems"
        :rules="rules"
        label-suffix=":"
        :label-width="90"
        label-position="right"
        :span="24"
        :gutter="16"
        :show-reset="false"
        :show-submit="false"
      />
    </FaDialog>
  </div>
</template>

<script setup lang="ts">
import AccessAPI, { type QqBotAccessRule } from "@/api/module_qqbot/access";
import type { SearchFormItem } from "@/components/forms/fa-search-bar/index.vue";
import type FaSearchBar from "@/components/forms/fa-search-bar/index.vue";
import type { FormItem } from "@/components/forms/fa-form/index.vue";
import type FaForm from "@/components/forms/fa-form/index.vue";
import { renderTableOperationCell, type TableOperationAction } from "@utils";
import type { ColumnOption } from "@/types/component";

defineOptions({
  name: "QqBotBlacklist",
  inheritAttrs: false,
});

const PERM_UPDATE = "module_qqbot:bot:update";

type BlacklistTab = "group" | "private";
type BlacklistSearchForm = { target_id?: string; remark?: string };

const activeTab = ref<BlacklistTab>("group");
const showSearchBar = ref(true);
const searchBarRef = ref<InstanceType<typeof FaSearchBar> | null>(null);

const searchForm = ref<BlacklistSearchForm>({ target_id: undefined, remark: undefined });

const searchItems = computed<SearchFormItem[]>(() => [
  {
    label: activeTab.value === "group" ? "群号" : "QQ号",
    key: "target_id",
    type: "input",
    placeholder: "精确搜索",
    clearable: true,
    span: 6,
  },
  {
    label: "备注",
    key: "remark",
    type: "input",
    placeholder: "备注关键字（模糊）",
    clearable: true,
    span: 6,
  },
]);

const faTableRef = ref<{ elTableRef?: { clearSelection: () => void } } | null>(null);
const { selectedRows, selectedIds, batchDeleting, onTableSelectionChange } =
  useTableSelection<QqBotAccessRule>();

const {
  columns,
  columnChecks,
  data,
  loading,
  pagination,
  getData,
  replaceSearchParams,
  resetSearchParams,
  handleSizeChange,
  handleCurrentChange,
  refreshData,
  refreshCreate,
  refreshRemove,
} = useTable({
  core: {
    apiFn: AccessAPI.listAccessRules,
    apiParams: { page_no: 1, page_size: 10, scope: "global", target_type: "group" },
    columnsFactory: (): ColumnOption<QqBotAccessRule>[] => [
      { type: "selection", width: 48, fixed: "left" },
      { type: "globalIndex", width: 56, label: "序号" },
      {
        prop: "target_id",
        label: "目标",
        minWidth: 220,
        useSlot: true,
        slotName: "target",
      },
      {
        prop: "remark",
        label: "备注",
        minWidth: 200,
        showOverflowTooltip: true,
      },
      {
        prop: "created_time",
        label: "添加时间",
        width: 180,
        showOverflowTooltip: true,
      },
      {
        prop: "operation",
        label: "操作",
        width: 130,
        fixed: "right",
        align: "center",
        formatter: (row: QqBotAccessRule) => formatOperationCell(row),
      },
    ],
  },
});

// ============ 查询 ============

/** 基础参数（每次查询必须携带 scope/target_type，否则 replaceSearchParams 会丢失） */
function buildBaseParams(extra?: BlacklistSearchForm): Record<string, unknown> {
  return {
    scope: "global",
    target_type: activeTab.value,
    target_id: extra?.target_id ? Number(extra.target_id) : undefined,
    remark: extra?.remark || undefined,
  };
}

async function handleTabChange(name: string | number) {
  activeTab.value = (name === "private" ? "private" : "group") as BlacklistTab;
  searchForm.value = { target_id: undefined, remark: undefined };
  replaceSearchParams(buildBaseParams());
  await getData();
}

async function handleSearchBarSearch(params: BlacklistSearchForm) {
  await searchBarRef.value?.validate?.();
  searchForm.value = { target_id: params.target_id, remark: params.remark };
  replaceSearchParams(buildBaseParams(params));
  await getData();
}

async function onResetSearch() {
  searchForm.value = { target_id: undefined, remark: undefined };
  await resetSearchParams();
  if (activeTab.value !== "group") {
    // resetSearchParams 恢复的是 apiParams（默认群 tab），切回当前 tab 的类型
    replaceSearchParams(buildBaseParams());
    await getData();
  }
}

// ============ 添加 ============

const addDialogVisible = ref(false);
const submitLoading = ref(false);
const formRenderKey = ref(0);
const dataFormRef = ref<InstanceType<typeof FaForm> | null>(null);

const formData = ref<{ target_type: BlacklistTab; target_id: string; remark: string }>({
  target_type: "group",
  target_id: "",
  remark: "",
});

const dialogFormItems = computed<FormItem[]>(() => [
  {
    label: "目标类型",
    key: "target_type",
    type: "radiogroup",
    span: 24,
    props: {
      options: [
        { label: "群", value: "group" },
        { label: "人", value: "private" },
      ],
    },
  },
  {
    label: "群号/QQ号",
    key: "target_id",
    type: "input",
    span: 24,
    props: { placeholder: "请输入群号或QQ号（纯数字）", clearable: true },
  },
  {
    label: "备注",
    key: "remark",
    type: "input",
    span: 24,
    props: { placeholder: "选填，如：测试群 / 捣乱用户", clearable: true },
  },
]);

const rules = reactive({
  target_id: [
    { required: true, message: "请输入群号/QQ号", trigger: "blur" },
    { pattern: /^[1-9]\d*$/, message: "必须是纯数字的群号/QQ号", trigger: "blur" },
  ],
});

function openAddDialog() {
  formData.value = { target_type: activeTab.value, target_id: "", remark: "" };
  formRenderKey.value += 1; // 重建表单，避免残留校验状态
  addDialogVisible.value = true;
}

async function handleSubmit() {
  const form = dataFormRef.value;
  if (!form) return;
  const valid = await (form.validate as () => Promise<boolean>)().catch(() => false);
  if (!valid) return;
  submitLoading.value = true;
  try {
    await AccessAPI.createAccessRule({
      scope: "global",
      target_type: formData.value.target_type,
      target_id: Number(formData.value.target_id),
      remark: formData.value.remark,
    });
    addDialogVisible.value = false;
    // 添加的类型与当前 tab 不一致时，自动切到对应 tab 展示结果
    if (formData.value.target_type !== activeTab.value) {
      activeTab.value = formData.value.target_type;
      replaceSearchParams(buildBaseParams());
    }
    await refreshCreate();
  } finally {
    submitLoading.value = false;
  }
}

// ============ 删除（成功/失败提示由请求拦截器统一处理） ============

async function deleteRow(row: QqBotAccessRule) {
  try {
    await confirmDelete(
      `确定将「${row.target_id}」移出系统黑名单吗？移出后机器人将恢复处理其消息。`
    );
  } catch {
    return;
  }
  await AccessAPI.deleteAccessRules([row.id]);
  faTableRef.value?.elTableRef?.clearSelection();
  await refreshRemove();
}

async function handleBatchDelete() {
  const ids = selectedIds.value;
  if (!ids.length) return;
  try {
    await confirmBatchDelete(
      ids.length,
      selectedRows.value.map((r) => String(r.target_id))
    );
  } catch {
    return;
  }
  batchDeleting.value = true;
  try {
    await AccessAPI.deleteAccessRules(ids);
    faTableRef.value?.elTableRef?.clearSelection();
    await refreshRemove();
  } finally {
    batchDeleting.value = false;
  }
}

function formatOperationCell(row: QqBotAccessRule) {
  const actions: TableOperationAction[] = [
    {
      key: "delete",
      label: "移出黑名单",
      artType: "delete",
      perm: PERM_UPDATE,
      run: () => {
        void deleteRow(row);
      },
    },
  ];
  return renderTableOperationCell(actions, {
    wrapperClass: "inline-flex flex-wrap items-center justify-end gap-1",
  });
}
</script>

<style lang="scss" scoped>
.blacklist-tabs {
  margin-bottom: 0;
}
</style>
