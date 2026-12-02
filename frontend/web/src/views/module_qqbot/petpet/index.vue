<template>
  <div class="fa-full-height">
    <FaSearchBar
      v-show="showSearchBar"
      v-model="searchForm"
      :items="searchItems"
      :is-expand="false"
      @search="search"
      @reset="resetSearch"
    />
    <ElCard class="fa-table-card" :style="{ 'margin-top': showSearchBar ? '12px' : '0' }">
      <FaTableHeader
        v-model:columns="columnChecks"
        v-model:showSearchBar="showSearchBar"
        :loading="loading"
        @refresh="loadTemplates"
      >
        <template #left
          ><ElButton
            type="primary"
            :disabled="loading || !templates.length"
            @click="openTest('roll')"
            >合成测试</ElButton
          ></template
        >
      </FaTableHeader>
      <FaTable
        row-key="key"
        :loading="loading"
        :data="pageData"
        :columns="columns"
        :pagination="pagination"
        empty-text="没有匹配的 Petpet 模板"
        @pagination:current-change="page = $event"
        @pagination:size-change="changeSize"
      >
        <template #aliases="{ row }">{{ row.aliases.join(" / ") || "—" }}</template>
        <template #tags="{ row }"
          ><div class="flex flex-wrap gap-1">
            <ElTag v-for="tag in row.tags" :key="tag" size="small">{{ tag }}</ElTag>
          </div></template
        >
        <template #type="{ row }"
          ><ElTag :type="row.type === 'GIF' ? 'success' : 'info'">{{
            row.type === "GIF" ? "GIF 动图" : "静态图片"
          }}</ElTag></template
        >
        <template #default_texts="{ row }">{{ row.default_texts.join(" / ") || "—" }}</template>
        <template #operation="{ row }"
          ><ElButton link type="primary" @click="openTest(row.key)">测试合成</ElButton
          ><ElButton
            v-hasPerm="'module_qqbot:bot:update'"
            link
            type="primary"
            @click="openRename(row)"
            >修改名称</ElButton
          ><ElButton
            v-hasPerm="'module_qqbot:bot:update'"
            link
            type="primary"
            @click="openMeaning(row)"
            >配置含义</ElButton
          ></template
        >
      </FaTable>
    </ElCard>
    <PetpetTestDialog
      v-model="testVisible"
      :templates="templates"
      :default-avatars="avatars"
      :initial-template="testTemplate"
    />
    <ElDialog
      v-model="renameVisible"
      title="修改模板名称"
      width="min(520px, 95vw)"
      :close-on-click-modal="!renaming"
      :close-on-press-escape="!renaming"
      :show-close="!renaming"
      destroy-on-close
    >
      <ElForm label-position="top" :disabled="renaming" @submit.prevent="saveRename">
        <ElFormItem label="模板标识（英文名称）" required>
          <ElInput
            v-model="renameForm.key"
            maxlength="64"
            placeholder="小写字母开头，仅限小写字母、数字和下划线"
          />
        </ElFormItem>
        <ElFormItem label="中文名称 / 触发别名">
          <ElInput v-model="renameForm.aliases" placeholder="多个名称用逗号分隔，例如：摸头,摸摸" />
        </ElFormItem>
        <p class="text-sm text-gray-500">保存后使用新名称触发表情；被替换的旧名称将不再生效。</p>
      </ElForm>
      <template #footer>
        <ElButton :disabled="renaming" @click="renameVisible = false">取消</ElButton>
        <ElButton type="primary" :loading="renaming" @click="saveRename">保存名称</ElButton>
      </template>
    </ElDialog>
    <ElDialog
      v-model="meaningVisible"
      :title="`配置含义 · ${editing?.key || ''}`"
      width="560px"
      :close-on-click-modal="!saving"
      :close-on-press-escape="!saving"
      :show-close="!saving"
      destroy-on-close
    >
      <p class="mb-4 text-sm text-gray-500">
        描述表情表达什么、适合什么场景；标签可补充同义情绪和动作。
      </p>
      <ElForm label-position="top">
        <ElFormItem label="含义" required
          ><ElInput
            v-model="meaningForm.meaning"
            type="textarea"
            :rows="3"
            maxlength="300"
            show-word-limit
        /></ElFormItem>
        <ElFormItem label="适用场景" required
          ><ElInput
            v-model="meaningForm.usage"
            type="textarea"
            :rows="3"
            maxlength="300"
            show-word-limit
            placeholder="例如：群友说累了、委屈时，主动摸头安慰"
        /></ElFormItem>
        <ElFormItem label="情绪 / 动作标签"
          ><ElSelect
            v-model="meaningForm.tags"
            multiple
            filterable
            allow-create
            default-first-option
            :multiple-limit="20"
            :reserve-keyword="false"
            class="w-full"
            placeholder="如：安慰、摸头、撒娇，输入后回车添加"
        /></ElFormItem>
      </ElForm>
      <template #footer
        ><ElButton :disabled="saving" @click="meaningVisible = false">取消</ElButton
        ><ElButton type="primary" :loading="saving" @click="saveMeaning"
          >保存含义</ElButton
        ></template
      >
    </ElDialog>
  </div>
</template>
<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import type { SearchFormItem } from "@/components/forms/fa-search-bar/index.vue";
import type { ColumnOption } from "@/types/component";
import { useTableColumns } from "@/hooks/core/useTableColumns";
import { PetpetAPI, type PetpetTemplate } from "@/api/module_qqbot/petpet";
import PetpetTestDialog from "./components/PetpetTestDialog.vue";
defineOptions({ name: "QqBotPetpet", inheritAttrs: false });
const templates = ref<PetpetTemplate[]>([]);
const avatars = ref({ from: "", to: "" });
const loading = ref(false);
const showSearchBar = ref(true);
const searchForm = ref({ keyword: "", type: "" });
const appliedSearch = ref({ keyword: "", type: "" });
const page = ref(1);
const pageSize = ref(10);
const searchItems: SearchFormItem[] = [
  {
    key: "keyword",
    label: "关键词",
    type: "input",
    placeholder: "模板名 / 别名 / 含义 / 标签",
    span: 12,
    props: { clearable: true },
  },
  {
    key: "type",
    label: "图片类型",
    type: "select",
    span: 6,
    props: { clearable: true },
    options: [
      { label: "GIF 动图", value: "GIF" },
      { label: "静态图片", value: "IMG" },
    ],
  },
];
const filtered = computed(() =>
  templates.value.filter((item) => {
    const keyword = appliedSearch.value.keyword.trim().toLowerCase();
    return (
      (!appliedSearch.value.type || item.type === appliedSearch.value.type) &&
      (!keyword ||
        [item.key, ...item.aliases, item.meaning, item.usage, ...item.tags]
          .join(" ")
          .toLowerCase()
          .includes(keyword))
    );
  })
);
const pageData = computed(() =>
  filtered.value.slice((page.value - 1) * pageSize.value, page.value * pageSize.value)
);
const pagination = computed(() => ({
  current: page.value,
  size: pageSize.value,
  total: filtered.value.length,
}));
const { columns, columnChecks } = useTableColumns((): ColumnOption<PetpetTemplate>[] => [
  { type: "globalIndex", label: "序号", width: 60 },
  { prop: "key", label: "模板", minWidth: 130 },
  { prop: "aliases", label: "中文别名", minWidth: 150, useSlot: true },
  { prop: "meaning", label: "含义", minWidth: 250, showOverflowTooltip: true },
  { prop: "usage", label: "适用场景", minWidth: 300, showOverflowTooltip: true },
  { prop: "tags", label: "标签", minWidth: 200, useSlot: true },
  { prop: "type", label: "类型", width: 110, useSlot: true },
  { prop: "avatar_count", label: "头像位", width: 85 },
  { prop: "avatar_rule", label: "头像分配", minWidth: 220, showOverflowTooltip: true },
  { prop: "default_texts", label: "默认文字", minWidth: 180, useSlot: true },
  { prop: "operation", label: "操作", width: 270, fixed: "right", useSlot: true },
]);
function search(params: { keyword?: string; type?: string }) {
  appliedSearch.value = { keyword: params.keyword || "", type: params.type || "" };
  page.value = 1;
}
function resetSearch() {
  searchForm.value = { keyword: "", type: "" };
  search(searchForm.value);
}
function changeSize(size: number) {
  pageSize.value = size;
  page.value = 1;
}
async function loadTemplates() {
  loading.value = true;
  try {
    const data = (await PetpetAPI.templates()).data.data;
    templates.value = data.templates.map((item) => ({
      ...item,
      meaning: item.meaning || "",
      usage: item.usage || "",
      tags: item.tags || [],
      avatar_roles: item.avatar_roles || [],
      avatar_rule: item.avatar_rule || "",
      default_texts: item.default_texts || [],
    }));
    avatars.value = data.avatars;
    page.value = 1;
  } finally {
    loading.value = false;
  }
}
const testVisible = ref(false);
const testTemplate = ref("roll");
function openTest(key: string) {
  testTemplate.value = templates.value.some((item) => item.key === key)
    ? key
    : templates.value[0]?.key || "";
  testVisible.value = true;
}
const meaningVisible = ref(false);
const renameVisible = ref(false);
const renaming = ref(false);
const renameForm = reactive({ template: "", key: "", aliases: "" });
function openRename(row: PetpetTemplate) {
  Object.assign(renameForm, { template: row.key, key: row.key, aliases: row.aliases.join("，") });
  renameVisible.value = true;
}
async function saveRename() {
  if (renaming.value) return;
  const key = renameForm.key.trim();
  const aliases = [
    ...new Set(
      renameForm.aliases
        .split(/[,，]/)
        .map((value) => value.trim())
        .filter(Boolean)
    ),
  ];
  if (!/^[a-z][a-z0-9_]{0,63}$/.test(key)) {
    ElMessage.warning("模板标识须以小写字母开头，仅含小写字母、数字和下划线，最多 64 位");
    return;
  }
  if (aliases.length > 20 || aliases.some((value) => value.length > 32 || /\s/.test(value))) {
    ElMessage.warning("别名最多 20 个，每个最多 32 字，不能包含空白字符");
    return;
  }
  renaming.value = true;
  try {
    await PetpetAPI.rename({ template: renameForm.template, key, aliases });
    if (testTemplate.value === renameForm.template) testTemplate.value = key;
    renameVisible.value = false;
    await loadTemplates();
  } finally {
    renaming.value = false;
  }
}
const editing = ref<PetpetTemplate | null>(null);
const meaningForm = reactive({ meaning: "", usage: "", tags: [] as string[] });
const saving = ref(false);
function openMeaning(row: PetpetTemplate) {
  editing.value = row;
  meaningForm.meaning = row.meaning;
  meaningForm.usage = row.usage;
  meaningForm.tags = [...row.tags];
  meaningVisible.value = true;
}
async function saveMeaning() {
  if (!editing.value || saving.value) return;
  const meaning = meaningForm.meaning.trim();
  const usage = meaningForm.usage.trim();
  if (!meaning || !usage) {
    ElMessage.warning("请填写表情含义和适用场景");
    return;
  }
  saving.value = true;
  try {
    await PetpetAPI.saveMeaning({
      template: editing.value.key,
      meaning,
      usage,
      tags: meaningForm.tags.map((tag) => tag.trim()).filter(Boolean),
    });
    meaningVisible.value = false;
    await loadTemplates();
  } finally {
    saving.value = false;
  }
}
onMounted(loadTemplates);
</script>
