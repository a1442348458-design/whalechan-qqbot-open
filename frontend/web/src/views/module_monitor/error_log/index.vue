<!-- 错误日志：后端运行期间 ERROR 级日志的查询 / 详情 / 删除 -->
<template>
  <div class="fa-full-height">
    <FaSearchBar
      v-show="showSearchBar"
      ref="searchBarRef"
      v-model="searchForm"
      :items="searchItems"
      :rules="searchBarRules"
      :is-expand="false"
      :show-expand="true"
      :show-reset="true"
      :show-search="true"
      :disabled-search="false"
      :default-expanded="true"
      @search="handleSearch"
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
            :perm-delete="[PERM_DELETE]"
            :delete-loading="batchDeleting"
            @delete="handleBatchDelete"
          />
        </template>
      </FaTableHeader>

      <FaTable
        ref="tableRef"
        row-key="id"
        :loading="loading"
        :data="data"
        :columns="columns"
        :pagination="pagination"
        @selection-change="onTableSelectionChange"
        @pagination:size-change="handleSizeChange"
        @pagination:current-change="handleCurrentChange"
      />
    </ElCard>

    <FaDialog
      v-model="dialogVisible.visible"
      :title="dialogVisible.title"
      width="860px"
      dialog-class="crud-embed-dialog"
      modal-class="crud-embed-dialog"
      form-mode="detail"
      @close="handleCloseDialog"
    >
      <FaDescriptions :column="4" :data="formData" :items="detailItems" label-width="110px" max-height="70vh">
        <template #level="{ row }">
          <ElTag :type="row?.level === 'CRITICAL' ? 'danger' : 'warning'" size="small" effect="dark">
            {{ row?.level }}
          </ElTag>
        </template>
        <template #message="{ row }">
          <div class="whitespace-pre-wrap break-all text-sm">{{ row?.message || "—" }}</div>
        </template>
        <template #traceback="{ row }">
          <pre v-if="row?.traceback" class="error-traceback">{{ row.traceback }}</pre>
          <span v-else class="text-gray-400">无堆栈信息</span>
        </template>
      </FaDescriptions>
    </FaDialog>
  </div>
</template>

<script setup lang="ts">
import ErrorLogAPI, { type ErrorLogPageQuery, type ErrorLogTable } from "@/api/module_monitor/error_log";
import type { SearchFormItem } from "@/components/forms/fa-search-bar/index.vue";
import type FaSearchBar from "@/components/forms/fa-search-bar/index.vue";
import FaDescriptions from "@/components/display/fa-descriptions/index.vue";
import FaTableHeader from "@/components/tables/fa-table-header/index.vue";
import { renderTableOperationCell, type TableOperationAction } from "@utils";
import type { ColumnOption } from "@/types/component";

defineOptions({
  name: "MonitorErrorLog",
  inheritAttrs: false,
});

const PERM_QUERY = "module_monitor:error_log:query";
const PERM_DELETE = "module_monitor:error_log:delete";

type SearchForm = {
  level?: string;
  exception_type?: string;
  module?: string;
  message?: string;
  created_time?: string[];
};

const showSearchBar = ref(true);
const searchBarRef = ref<InstanceType<typeof FaSearchBar> | null>(null);
const searchBarRules: Record<string, unknown> = {};

const searchForm = ref<SearchForm>({
  level: undefined,
  exception_type: undefined,
  module: undefined,
  message: undefined,
  created_time: undefined,
});

const LEVEL_OPTIONS = [
  { label: "ERROR", value: "ERROR" },
  { label: "CRITICAL", value: "CRITICAL" },
] as const;

const searchItems = computed<SearchFormItem[]>(() => [
  {
    label: "级别",
    key: "level",
    type: "select",
    placeholder: "全部级别",
    clearable: true,
    span: 6,
    options: LEVEL_OPTIONS,
  },
  {
    label: "异常类型",
    key: "exception_type",
    type: "input",
    placeholder: "如 ValueError",
    clearable: true,
    span: 6,
  },
  {
    label: "来源模块",
    key: "module",
    type: "input",
    placeholder: "如 app.modules.qqbot",
    clearable: true,
    span: 6,
  },
  {
    label: "错误信息",
    key: "message",
    type: "input",
    placeholder: "错误信息关键词",
    clearable: true,
    span: 6,
  },
  {
    label: "发生时间",
    key: "created_time",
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
]);

function buildReplaceParams(u: SearchForm): Record<string, unknown> {
  return {
    level: u.level,
    exception_type: u.exception_type,
    module: u.module,
    message: u.message,
    created_time: Array.isArray(u.created_time) && u.created_time.length === 2 ? u.created_time : undefined,
  };
}

const tableRef = ref<{ elTableRef?: { clearSelection: () => void } } | null>(null);
const { selectedRows, selectedIds, batchDeleting, onTableSelectionChange } = useTableSelection<ErrorLogTable>();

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
  refreshRemove,
} = useTable({
  core: {
    apiFn: ErrorLogAPI.list,
    apiParams: { page_no: 1, page_size: 10 },
    columnsFactory: (): ColumnOption<ErrorLogTable>[] => [
      { type: "selection", width: 48, fixed: "left" },
      { type: "globalIndex", width: 56, label: "序号" },
      {
        prop: "level",
        label: "级别",
        width: 96,
        align: "center",
        formatter: (row: ErrorLogTable) =>
          h("span", { class: row.level === "CRITICAL" ? "text-red-500 font-medium" : "text-orange-500 font-medium" }, row.level),
      },
      { prop: "message", label: "错误信息", minWidth: 280, showOverflowTooltip: true },
      { prop: "exception_type", label: "异常类型", minWidth: 130, showOverflowTooltip: true },
      { prop: "module", label: "来源模块", minWidth: 180, showOverflowTooltip: true },
      { prop: "function", label: "函数", minWidth: 140, showOverflowTooltip: true },
      { prop: "line", label: "行号", width: 70, align: "center" },
      { prop: "created_time", label: "发生时间", width: 168, sortable: true, showOverflowTooltip: true },
      {
        prop: "operation",
        label: "操作",
        width: 150,
        fixed: "right",
        align: "center",
        formatter: (row: ErrorLogTable) => formatActionCell(row),
      },
    ],
  },
});

// ============ 查询 ============

async function handleSearch(params: SearchForm) {
  await searchBarRef.value?.validate?.();
  replaceSearchParams(buildReplaceParams(params));
  await getData();
}

function onResetSearch() {
  searchForm.value = {
    level: undefined,
    exception_type: undefined,
    module: undefined,
    message: undefined,
    created_time: undefined,
  };
  void resetSearchParams();
}

// ============ 详情 ============

const formData = ref<ErrorLogTable>({} as ErrorLogTable);
const detailItems: import("@/components/display/fa-descriptions/index.vue").DescriptionsItem[] = [
  { label: "级别", prop: "level", slot: "level" },
  { label: "异常类型", prop: "exception_type" },
  { label: "来源模块", prop: "module" },
  { label: "函数", prop: "function" },
  { label: "行号", prop: "line" },
  { label: "发生时间", prop: "created_time" },
  { label: "错误信息", prop: "message", slot: "message", span: 4 },
  { label: "堆栈信息", prop: "traceback", slot: "traceback", span: 4 },
];

const { dialogVisible, closeDialog } = useCrudDialog();

function handleCloseDialog() {
  closeDialog();
  Object.assign(formData.value, {});
}

async function handleOpenDetail(id: number) {
  dialogVisible.title = "错误日志详情";
  const response = await ErrorLogAPI.detail(id);
  Object.assign(formData.value, response.data.data ?? {});
  dialogVisible.visible = true;
}

// ============ 删除 ============

async function deleteRow(id: number) {
  try {
    await confirmDelete(`确定删除该条错误日志吗？`);
    await ErrorLogAPI.delete([id]);
    tableRef.value?.elTableRef?.clearSelection();
    await refreshRemove();
  } catch {
    /* 用户取消 */
  }
}

async function handleBatchDelete() {
  const ids = selectedIds.value;
  if (ids.length === 0) return;
  try {
    await confirmBatchDelete(ids.length, selectedRows.value.map((r) => String(r.id)));
    batchDeleting.value = true;
    await ErrorLogAPI.delete(ids);
    tableRef.value?.elTableRef?.clearSelection();
    await refreshRemove();
  } catch {
    /* 用户取消 */
  } finally {
    batchDeleting.value = false;
  }
}

function buildRowActions(row: ErrorLogTable): TableOperationAction[] {
  return [
    {
      key: "detail",
      label: "详情",
      artType: "view",
      perm: PERM_QUERY,
      run: () => {
        if (row.id != null) void handleOpenDetail(row.id);
      },
    },
    {
      key: "delete",
      label: "删除",
      artType: "delete",
      icon: "ri:delete-bin-4-line",
      perm: PERM_DELETE,
      run: () => {
        if (row.id != null) void deleteRow(row.id);
      },
    },
  ];
}

function formatActionCell(row: ErrorLogTable) {
  return renderTableOperationCell(buildRowActions(row), {
    wrapperClass: "inline-flex flex-wrap items-center justify-end gap-1",
  });
}
</script>

<style scoped>
.error-traceback {
  margin: 0;
  padding: 12px;
  max-height: 320px;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-all;
  font-size: 12px;
  line-height: 1.6;
  color: #c0392b;
  background: #fdf2f0;
  border: 1px solid #f5c6c0;
  border-radius: 6px;
  font-family: Consolas, Monaco, "Courier New", monospace;
}
</style>
