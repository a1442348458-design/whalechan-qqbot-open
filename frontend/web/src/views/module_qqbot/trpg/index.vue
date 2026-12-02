<!-- TRPG 剧本管理：查询 + 新增/编辑 + 删除（后台管理员维护，用户也可在群内 #创建剧本） -->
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
            :add-perm="[PERM_UPDATE]"
            :remove-ids="selectedIds"
            :perm-delete="[PERM_UPDATE]"
            :delete-loading="batchDeleting"
            @add="openCreate"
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

    <!-- 新增/编辑弹窗 -->
    <ElDialog v-model="dialogVisible" :title="editingId ? '编辑剧本' : '新增剧本'" width="680px" destroy-on-close>
      <ElForm ref="formRef" :model="form" :rules="formRules" label-width="88px" label-suffix=":">
        <ElFormItem label="剧本名称" prop="name">
          <ElInput v-model="form.name" placeholder="如：迷雾庄园、哥布林古墓" maxlength="128" clearable />
        </ElFormItem>
        <ElFormItem label="规则系统" prop="system">
          <ElSelect v-model="form.system" class="w-full">
            <ElOption v-for="s in SYSTEM_OPTIONS" :key="s.value" :label="s.label" :value="s.value" />
          </ElSelect>
        </ElFormItem>
        <ElFormItem label="风格">
          <ElInput v-model="form.tone" placeholder="如：史诗奇幻 / 克苏鲁恐怖 / 轻松幽默" maxlength="64" clearable />
        </ElFormItem>
        <ElFormItem label="剧本简介">
          <ElInput v-model="form.summary" type="textarea" :rows="2" placeholder="一句话介绍这个冒险" maxlength="500" />
        </ElFormItem>
        <ElFormItem label="主线大纲">
          <ElInput
            v-model="form.outline"
            type="textarea"
            :rows="4"
            placeholder="每行一个阶段，如：&#10;开端：调查员受托调查闹鬼宅邸&#10;发展：灵异现象升级，真相浮现&#10;高潮：阻止邪教仪式"
          />
        </ElFormItem>
        <ElFormItem label="世界观">
          <ElInput v-model="form.world_setting" type="textarea" :rows="3" placeholder="世界观/背景设定，AI DM 会据此展开" />
        </ElFormItem>
        <ElFormItem label="自定义规则">
          <ElInput v-model="form.system_prompt" type="textarea" :rows="3" placeholder="可选：自定义规则提示词，留空则用规则系统默认规则" />
        </ElFormItem>
      </ElForm>
      <template #footer>
        <ElButton @click="dialogVisible = false">取消</ElButton>
        <ElButton type="primary" :loading="saving" @click="handleSave">保存</ElButton>
      </template>
    </ElDialog>
  </div>
</template>

<script setup lang="ts">
import TrpgAPI, { type TrpgScenario, type TrpgScenarioForm } from "@/api/module_qqbot/trpg";
import type { SearchFormItem } from "@/components/forms/fa-search-bar/index.vue";
import type FaSearchBar from "@/components/forms/fa-search-bar/index.vue";
import FaTableHeader from "@/components/tables/fa-table-header/index.vue";
import { renderTableOperationCell, type TableOperationAction } from "@utils";
import type { ColumnOption } from "@/types/component";

defineOptions({
  name: "QqBotTrpg",
  inheritAttrs: false,
});

const PERM_UPDATE = "module_qqbot:bot:update";

const SYSTEM_OPTIONS = [
  { label: "D&D 5e", value: "dnd5e" },
  { label: "COC 7e", value: "coc7e" },
  { label: "自定义", value: "custom" },
] as const;

type SearchForm = {
  name?: string;
  system?: string;
};

const showSearchBar = ref(true);
const searchBarRef = ref<InstanceType<typeof FaSearchBar> | null>(null);
const searchBarRules: Record<string, unknown> = {};

const searchForm = ref<SearchForm>({ name: undefined, system: undefined });

const searchItems = computed<SearchFormItem[]>(() => [
  { label: "剧本名称", key: "name", type: "input", placeholder: "请输入剧本名称", clearable: true, span: 6 },
  {
    label: "规则系统",
    key: "system",
    type: "select",
    placeholder: "全部",
    clearable: true,
    span: 6,
    options: SYSTEM_OPTIONS,
  },
]);

function buildReplaceParams(u: SearchForm): Record<string, unknown> {
  return { name: u.name, system: u.system };
}

const tableRef = ref<{ elTableRef?: { clearSelection: () => void } } | null>(null);
const { selectedRows, selectedIds, batchDeleting, onTableSelectionChange } = useTableSelection<TrpgScenario>();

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
    apiFn: TrpgAPI.list,
    apiParams: { page_no: 1, page_size: 10 },
    columnsFactory: (): ColumnOption<TrpgScenario>[] => [
      { type: "selection", width: 48, fixed: "left" },
      { type: "globalIndex", width: 56, label: "序号" },
      { prop: "name", label: "剧本名称", minWidth: 160, showOverflowTooltip: true },
      {
        prop: "system",
        label: "规则系统",
        width: 110,
        align: "center",
        formatter: (row: TrpgScenario) => SYSTEM_OPTIONS.find((s) => s.value === row.system)?.label ?? row.system,
      },
      { prop: "tone", label: "风格", minWidth: 120, showOverflowTooltip: true },
      { prop: "summary", label: "简介", minWidth: 220, showOverflowTooltip: true },
      {
        prop: "enabled",
        label: "状态",
        width: 80,
        align: "center",
        formatter: (row: TrpgScenario) => (row.enabled ? "启用" : "停用"),
      },
      { prop: "created_time", label: "创建时间", width: 168, showOverflowTooltip: true },
      {
        prop: "operation",
        label: "操作",
        width: 150,
        fixed: "right",
        align: "center",
        formatter: (row: TrpgScenario) => formatActionCell(row),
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
  searchForm.value = { name: undefined, system: undefined };
  void resetSearchParams();
}

// ============ 新增/编辑 ============

const dialogVisible = ref(false);
const saving = ref(false);
const editingId = ref<number | null>(null);
const formRef = ref<{ validate: () => Promise<boolean> } | null>(null);

const form = reactive<TrpgScenarioForm>({
  name: "",
  system: "dnd5e",
  tone: "",
  summary: "",
  outline: "",
  world_setting: "",
  system_prompt: "",
});

const formRules = {
  name: [{ required: true, message: "请输入剧本名称", trigger: "blur" }],
};

function resetForm() {
  form.name = "";
  form.system = "dnd5e";
  form.tone = "";
  form.summary = "";
  form.outline = "";
  form.world_setting = "";
  form.system_prompt = "";
}

function openCreate() {
  editingId.value = null;
  resetForm();
  dialogVisible.value = true;
}

function openEdit(row: TrpgScenario) {
  editingId.value = row.id;
  form.name = row.name;
  form.system = row.system;
  form.tone = row.tone;
  form.summary = row.summary;
  form.outline = row.outline;
  form.world_setting = row.world_setting;
  form.system_prompt = row.system_prompt;
  dialogVisible.value = true;
}

async function handleSave() {
  if (!(await formRef.value?.validate())) return;
  saving.value = true;
  try {
    const payload: TrpgScenarioForm = { ...form };
    if (editingId.value != null) {
      await TrpgAPI.update(editingId.value, payload);
    } else {
      await TrpgAPI.create(payload);
    }
    dialogVisible.value = false;
    await getData();
  } finally {
    saving.value = false;
  }
}

// ============ 删除 ============

async function deleteRow(id: number, name: string) {
  try {
    await confirmDelete(`确定删除剧本「${name}」吗？`);
    await TrpgAPI.delete([id]);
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
    await confirmBatchDelete(ids.length, selectedRows.value.map((r) => r.name));
    batchDeleting.value = true;
    await TrpgAPI.delete(ids);
    tableRef.value?.elTableRef?.clearSelection();
    await refreshRemove();
  } catch {
    /* 用户取消 */
  } finally {
    batchDeleting.value = false;
  }
}

function buildRowActions(row: TrpgScenario): TableOperationAction[] {
  return [
    {
      key: "edit",
      label: "编辑",
      artType: "edit",
      perm: PERM_UPDATE,
      run: () => openEdit(row),
    },
    {
      key: "delete",
      label: "删除",
      artType: "delete",
      perm: PERM_UPDATE,
      run: () => {
        void deleteRow(row.id, row.name);
      },
    },
  ];
}

function formatActionCell(row: TrpgScenario) {
  return renderTableOperationCell(buildRowActions(row), {
    wrapperClass: "inline-flex flex-wrap items-center justify-end gap-1",
  });
}
</script>
