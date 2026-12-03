<!-- QQ 机器人表情包：上传图片 + 配置含义（供 AI 智能调用） -->
<template>
  <div class="fa-full-height" style="overflow-y: auto">
    <FaSearchBar
      v-show="showSearchBar"
      v-model="searchForm"
      :items="searchItems"
      :is-expand="false"
      :show-reset="true"
      :show-search="true"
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
          <ElUpload
            :show-file-list="false"
            accept=".png,.jpg,.jpeg,.gif,.webp,.bmp"
            :before-upload="beforeUpload"
            :http-request="handleUpload"
          >
            <ElButton
              v-hasPerm="PERM_UPDATE"
              type="primary"
              :icon="UploadFilled"
              :loading="uploading"
            >
              上传图片
            </ElButton>
          </ElUpload>
        </template>
      </FaTableHeader>
      <FaTable
        row-key="file"
        :loading="loading"
        :data="data"
        :columns="columns"
        :pagination="pagination"
        empty-text="暂无匹配的表情包"
        @pagination:size-change="handleSizeChange"
        @pagination:current-change="handleCurrentChange"
      >
        <template #preview="{ row }">
          <ElImage
            :src="row.data_url"
            fit="contain"
            style="width: 64px; height: 64px"
            :preview-src-list="[row.data_url]"
            preview-teleported
          />
        </template>
        <template #meaning="{ row }">{{ row.meaning || "未配置含义" }}</template>
        <template #tags="{ row }">
          <div class="flex flex-wrap gap-1">
            <ElTag v-for="tag in row.tags" :key="tag" size="small">{{ tag }}</ElTag>
          </div>
        </template>
        <template #status="{ row }"
          ><ElTag
            :type="
              row.status === 'ready' ? 'success' : row.status === 'pending' ? 'warning' : 'danger'
            "
            >{{ statusLabels[row.status] }}</ElTag
          ><ElTag v-if="!row.enabled" type="info">已禁用</ElTag></template
        >
        <template #source="{ row }">
          <ElTag :type="row.source === 'collected' ? 'success' : 'info'">{{
            row.source === "collected" ? "聊天收集" : "后台上传"
          }}</ElTag>
        </template>
      </FaTable>
    </ElCard>

    <!-- 配置含义弹窗 -->
    <ElDialog v-model="dialogVisible" title="配置表情含义" width="560px" destroy-on-close>
      <div v-if="current" class="flex gap-4">
        <div class="dialog-thumb">
          <ElImage :src="current.data_url" fit="contain" />
        </div>
        <div class="min-w-0 flex-1">
          <div class="mb-2 truncate text-xs text-gray-400" :title="current.file">
            {{ current.file }}
          </div>
          <div v-if="current.image_md5" class="mb-2 break-all text-xs text-gray-500">
            MD5：<code>{{ current.image_md5 }}</code>
          </div>
          <ElForm label-width="64px" label-suffix=":">
            <ElFormItem label="含义">
              <ElInput
                v-model="editForm.meaning"
                placeholder="如：笑、疑问、生气、点赞"
                maxlength="64"
                clearable
              />
            </ElFormItem>
            <ElFormItem label="画面描述"
              ><ElInput v-model="editForm.description" type="textarea" maxlength="400"
            /></ElFormItem>
            <ElFormItem label="图中文字"
              ><ElInput v-model="editForm.ocr" type="textarea" maxlength="500"
            /></ElFormItem>
            <ElFormItem label="语气"
              ><ElInput v-model="editForm.tone" maxlength="80" placeholder="如：真诚、反讽、调侃"
            /></ElFormItem>
            <ElFormItem label="适用场景"
              ><ElInput v-model="editForm.usage" type="textarea" maxlength="400"
            /></ElFormItem>
            <ElFormItem label="不适用"
              ><ElInput v-model="editForm.avoid" type="textarea" maxlength="300"
            /></ElFormItem>
            <ElFormItem label="审核"
              ><ElSelect v-model="editForm.status"
                ><ElOption label="待确认" value="pending" /><ElOption
                  label="确认可用"
                  value="ready" /><ElOption label="拒绝使用" value="rejected" /></ElSelect
            ></ElFormItem>
            <ElFormItem label="启用"><ElSwitch v-model="editForm.enabled" /></ElFormItem>
            <p v-if="current.confidence != null" class="text-xs text-gray-400">
              识别置信度 {{ Math.round(current.confidence * 100) }}%
              {{ current.duplicate_of ? " · 疑似重复，请核对原图" : "" }}
            </p>
            <ElFormItem label="标签">
              <ElSelect
                v-model="editForm.tags"
                multiple
                filterable
                allow-create
                default-first-option
                :reserve-keyword="false"
                placeholder="输入后回车添加，如：开心、哈哈"
                class="w-full"
              />
            </ElFormItem>
          </ElForm>
        </div>
      </div>
      <template #footer>
        <ElButton @click="dialogVisible = false">取消</ElButton>
        <ElButton type="primary" :loading="saving" @click="handleSave">保存</ElButton>
      </template>
    </ElDialog>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive } from "vue";
import { useTable } from "@/hooks/core/useTable";
import { ElMessage, ElMessageBox } from "element-plus";
import type { UploadRequestOptions } from "element-plus";
import { UploadFilled } from "@element-plus/icons-vue";
import type { SearchFormItem } from "@/components/forms/fa-search-bar/index.vue";
import type { ColumnOption } from "@/types/component";
import { renderTableOperationCell } from "@utils";
import EmojiAPI, { type QqBotEmoji, type QqBotEmojiQuery } from "@/api/module_qqbot/emoji";

defineOptions({
  name: "QqBotEmoji",
  inheritAttrs: false,
});

const PERM_UPDATE = "module_qqbot:bot:update";
const statusLabels: Record<string, string> = {
  ready: "可用",
  pending: "待确认",
  rejected: "已拒绝",
};

const analyzing = ref(false);
const uploading = ref(false);
const saving = ref(false);
const showSearchBar = ref(true);
type EmojiSearchForm = Pick<QqBotEmojiQuery, "keyword" | "source" | "configured" | "status">;
const searchForm = ref<EmojiSearchForm>({
  keyword: undefined,
  source: undefined,
  configured: undefined,
});
const searchItems: SearchFormItem[] = [
  {
    label: "审核状态",
    key: "status",
    type: "select",
    span: 6,
    props: { clearable: true },
    options: [
      { label: "可用", value: "ready" },
      { label: "待确认", value: "pending" },
      { label: "已拒绝", value: "rejected" },
    ],
  },
  {
    label: "关键词",
    key: "keyword",
    type: "input",
    placeholder: "含义 / 标签 / 场景 / 图中文字 / MD5",
    props: { clearable: true },
    span: 6,
  },
  {
    label: "来源",
    key: "source",
    type: "select",
    placeholder: "全部来源",
    props: { clearable: true },
    span: 6,
    options: [
      { label: "后台上传", value: "upload" },
      { label: "聊天收集", value: "collected" },
    ],
  },
  {
    label: "含义状态",
    key: "configured",
    type: "select",
    placeholder: "全部状态",
    props: { clearable: true },
    span: 6,
    options: [
      { label: "已配置", value: true },
      { label: "未配置", value: false },
    ],
  },
];

// 将图库接口适配为项目统一分页契约，查询和刷新由 useTable 处理。
async function fetchEmojiPage(params: QqBotEmojiQuery) {
  const res = await EmojiAPI.listEmojis(params);
  const result = res.data.data;
  const page_no = params.page_no || 1;
  const page_size = params.page_size || 10;
  return {
    items: result.emojis,
    total: result.total,
    page_no,
    page_size,
    has_next: page_no * page_size < result.total,
  };
}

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
  refreshUpdate,
  refreshRemove,
} = useTable({
  core: {
    apiFn: fetchEmojiPage,
    apiParams: { page_no: 1, page_size: 10 },
    columnsFactory: (): ColumnOption<QqBotEmoji>[] => [
      { type: "globalIndex", label: "序号", width: 60 },
      { prop: "data_url", label: "预览", width: 100, useSlot: true, slotName: "preview" },
      { prop: "file", label: "文件名", minWidth: 180, showOverflowTooltip: true },
      { prop: "meaning", label: "含义", minWidth: 130, useSlot: true },
      { prop: "status", label: "审核状态", width: 150, useSlot: true },
      { prop: "usage", label: "适用场景", minWidth: 180, showOverflowTooltip: true },
      { prop: "tone", label: "语气", width: 100 },
      { prop: "tags", label: "标签", minWidth: 180, useSlot: true },
      { prop: "source", label: "来源", width: 110, useSlot: true },
      { prop: "source_group_id", label: "来源群", width: 130 },
      { prop: "source_user_id", label: "发送者 QQ", width: 130 },
      {
        prop: "operation",
        label: "操作",
        width: 220,
        fixed: "right",
        align: "center",
        formatter: (row) =>
          renderTableOperationCell([
            {
              key: "analyze",
              label: "识图",
              artType: "edit",
              perm: PERM_UPDATE,
              run: () => {
                void analyzeOne(row);
              },
            },
            {
              key: "edit",
              label: "配置含义",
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
                void handleDelete(row);
              },
            },
          ]),
      },
    ],
  },
});

async function handleSearch(params: EmojiSearchForm) {
  replaceSearchParams({
    keyword: params.keyword?.trim() || undefined,
    source: params.source || undefined,
    status: params.status || undefined,
    configured: typeof params.configured === "boolean" ? params.configured : undefined,
  });
  await getData();
}

async function onResetSearch() {
  searchForm.value = { keyword: undefined, source: undefined, configured: undefined };
  await resetSearchParams();
}

const dialogVisible = ref(false);
const current = ref<QqBotEmoji | null>(null);
const editForm = reactive({
  meaning: "",
  tags: [] as string[],
  description: "",
  ocr: "",
  tone: "",
  usage: "",
  avoid: "",
  status: "pending" as "ready" | "pending" | "rejected",
  enabled: true,
});

const ALLOWED_EXTS = ["png", "jpg", "jpeg", "gif", "webp", "bmp"];

function beforeUpload(file: File) {
  const ext = file.name.split(".").pop()?.toLowerCase() || "";
  if (!ALLOWED_EXTS.includes(ext)) {
    ElMessage.warning(`仅支持 ${ALLOWED_EXTS.join(" / ")} 格式`);
    return false;
  }
  if (file.size > 5 * 1024 * 1024) {
    ElMessage.warning("图片大小不能超过 5MB");
    return false;
  }
  return true;
}

async function handleUpload(options: UploadRequestOptions) {
  uploading.value = true;
  try {
    await EmojiAPI.uploadEmoji(options.file as File);
    await refreshCreate();
  } finally {
    uploading.value = false;
  }
}

function openEdit(e: QqBotEmoji) {
  current.value = e;
  editForm.meaning = e.meaning || "";
  editForm.tags = [...(e.tags || [])];
  editForm.description = e.description || "";
  editForm.ocr = e.ocr || "";
  editForm.tone = e.tone || "";
  editForm.usage = e.usage || "";
  editForm.avoid = e.avoid || "";
  editForm.status = e.status || "pending";
  editForm.enabled = e.enabled ?? true;
  dialogVisible.value = true;
}

async function handleSave() {
  if (!current.value) return;
  saving.value = true;
  try {
    await EmojiAPI.saveEmoji({
      ...editForm,
      file: current.value.file,
      meaning: editForm.meaning.trim(),
      tags: editForm.tags.map((t) => t.trim()).filter(Boolean),
    });
    dialogVisible.value = false;
    await refreshUpdate();
  } finally {
    saving.value = false;
  }
}

async function analyzeOne(row: QqBotEmoji) {
  if (analyzing.value) return;
  analyzing.value = true;
  try {
    const result = await EmojiAPI.analyzeEmoji(row.file);
    openEdit({ ...row, ...result.data.data });
    await refreshUpdate();
  } finally {
    analyzing.value = false;
  }
}
async function handleDelete(e: QqBotEmoji) {
  try {
    await ElMessageBox.confirm(`确定删除表情包「${e.file}」吗？`, "删除表情包", {
      type: "warning",
      confirmButtonText: "删除",
      cancelButtonText: "取消",
    });
  } catch {
    return;
  }
  await EmojiAPI.deleteEmoji(e.file);
  await refreshRemove();
}
</script>

<style lang="scss" scoped>
.dialog-thumb {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  width: 140px;
  height: 140px;
  background: var(--el-fill-color-light, #f7f8fa);
  border-radius: 8px;

  :deep(.el-image) {
    max-width: 100%;
    max-height: 100%;
  }
}
</style>
