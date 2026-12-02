<template>
  <div class="fa-full-height" style="overflow-y: auto">
    <FaSearchBar
      v-show="showSearchBar"
      v-model="searchForm"
      :items="searchItems"
      :is-expand="false"
      @search="handleSearch"
      @reset="handleReset"
    />

    <ElCard class="fa-table-card" :style="{ marginTop: showSearchBar ? '12px' : '0' }">
      <FaTableHeader
        v-model:columns="columnChecks"
        v-model:showSearchBar="showSearchBar"
        :loading="loading"
        @refresh="refreshData"
      >
        <template #left>
          <ElButton v-hasPerm="PERM_UPDATE" type="primary" :icon="Plus" @click="openUpload">
            新增
          </ElButton>
        </template>
      </FaTableHeader>

      <FaTable
        row-key="id"
        :data="data"
        :columns="columns"
        :loading="loading"
        :pagination="pagination"
        empty-text="暂无吊图"
        @pagination:size-change="handleSizeChange"
        @pagination:current-change="handleCurrentChange"
      >
        <template #thumbnail="{ row }">
          <button
            v-if="row.thumbnail"
            type="button"
            class="thumbnail-button"
            :aria-label="`预览 ${row.filename}`"
            @click="openPreview(row)"
          >
            <img :src="row.thumbnail" alt="" class="thumbnail" />
          </button>
          <span v-else>—</span>
        </template>
        <template #operation="{ row }">
          <ElButton link type="primary" @click="openPreview(row)">预览</ElButton>
          <ElButton
            link
            type="primary"
            :loading="downloading.has(row.id)"
            @click="downloadImage(row)"
          >
            下载
          </ElButton>
          <ElButton v-hasPerm="PERM_UPDATE" link type="danger" @click="removeImage(row)">
            删除
          </ElButton>
        </template>
      </FaTable>
    </ElCard>

    <ElDialog
      v-model="uploadVisible"
      title="新增吊图"
      width="min(560px, calc(100vw - 32px))"
      destroy-on-close
      :show-close="pendingUploads === 0"
      :close-on-click-modal="false"
      :close-on-press-escape="pendingUploads === 0"
    >
      <ElUpload
        drag
        multiple
        accept=".jpg,.jpeg,.png,.gif,.webp,.bmp"
        :show-file-list="false"
        :http-request="({ file }) => queueUpload(file)"
      >
        <ElIcon class="el-icon--upload"><UploadFilled /></ElIcon>
        <div class="el-upload__text">拖入或粘贴图片即开始上传，也可<em>点击选择</em></div>
        <template #tip>
          <div class="el-upload__tip">
            按 Ctrl+V 或 ⌘+V 粘贴。支持 JPG、PNG、GIF、WebP、BMP，单张最多 10 MB。
          </div>
        </template>
      </ElUpload>

      <ul v-if="uploadRows.length" class="upload-results" aria-label="上传结果" aria-live="polite">
        <li v-for="item in uploadRows" :key="item.uid" class="upload-result">
          <span class="upload-name" :title="item.name">{{ item.name }}</span>
          <ElTag :type="uploadStatus[item.status].type" size="small">
            {{ uploadStatus[item.status].label }}
          </ElTag>
          <span v-if="item.error" class="upload-error">{{ item.error }}</span>
        </li>
      </ul>

      <template #footer>
        <ElButton type="primary" :disabled="pendingUploads > 0" @click="uploadVisible = false">
          {{ pendingUploads ? `正在处理 ${pendingUploads} 张` : "完成" }}
        </ElButton>
      </template>
    </ElDialog>

    <ElDialog
      v-model="previewVisible"
      :title="previewTitle"
      width="min(760px, calc(100vw - 32px))"
      destroy-on-close
      @close="clearPreview"
    >
      <div v-loading="previewLoading" class="preview-panel">
        <img v-if="previewUrl" :src="previewUrl" :alt="previewTitle" class="preview-image" />
        <span v-else-if="!previewLoading">图片加载失败</span>
      </div>
    </ElDialog>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, reactive, ref, watch } from "vue";
import { ElMessageBox } from "element-plus";
import { Plus, UploadFilled } from "@element-plus/icons-vue";
import MemeArchiveAPI, { type MemeListItem, type MemeQuery } from "@/api/module_qqbot/meme_archive";
import type { SearchFormItem } from "@/components/forms/fa-search-bar/index.vue";
import { useTable } from "@/hooks/core/useTable";
import type { ColumnOption } from "@/types/component";
import { formatToDateTime } from "@utils";
import download from "@/utils/download";

defineOptions({ name: "QqBotMemeArchive", inheritAttrs: false });

const PERM_UPDATE = "module_qqbot:meme_archive:update";
const MAX_IMAGE_BYTES = 10 * 1024 * 1024;
type SearchForm = Pick<MemeQuery, "keyword">;

const showSearchBar = ref(true);
const searchForm = ref<SearchForm>({ keyword: undefined });
const searchItems: SearchFormItem[] = [
  { label: "文件名", key: "keyword", type: "input", props: { clearable: true }, span: 8 },
];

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
    apiFn: MemeArchiveAPI.list,
    apiParams: { page_no: 1, page_size: 10 },
    columnsFactory: (): ColumnOption<MemeListItem>[] => [
      { prop: "thumbnail", label: "缩略图", width: 92, useSlot: true },
      { prop: "filename", label: "文件名", minWidth: 180, showOverflowTooltip: true },
      { prop: "size", label: "大小", width: 112, formatter: (row) => formatSize(row.size) },
      {
        prop: "created_time",
        label: "上传时间",
        width: 176,
        formatter: (row) => formatToDateTime(row.created_time),
      },
      { prop: "operation", label: "操作", width: 164, useSlot: true },
    ],
  },
});

function handleSearch(params: SearchForm) {
  replaceSearchParams({ keyword: params.keyword?.trim() || undefined });
  return getData();
}

function handleReset() {
  searchForm.value = { keyword: undefined };
  return resetSearchParams();
}

function formatSize(size: number) {
  if (size < 1024) return `${size} B`;
  if (size < 1024 ** 2) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / 1024 ** 2).toFixed(1)} MB`;
}

const uploadStatus = {
  waiting: { type: "info", label: "等待上传" },
  uploading: { type: "primary", label: "上传中" },
  success: { type: "success", label: "已保存" },
  error: { type: "danger", label: "失败" },
} as const;

interface UploadRow {
  uid: number;
  name: string;
  status: keyof typeof uploadStatus;
  error: string;
}

const uploadVisible = ref(false);
const uploadRows = ref<UploadRow[]>([]);
const pendingUploads = ref(0);
let nextUploadId = 0;
let uploadQueue: Promise<void> = Promise.resolve();
let archiveChanged = false;

watch(uploadVisible, (visible, _, onCleanup) => {
  if (!visible) return;

  document.addEventListener("paste", handleUploadPaste);
  onCleanup(() => document.removeEventListener("paste", handleUploadPaste));
});

function openUpload() {
  uploadRows.value = [];
  uploadVisible.value = true;
}

function handleUploadPaste(event: ClipboardEvent) {
  const images = Array.from(event.clipboardData?.files ?? []).filter((file) =>
    file.type.startsWith("image/")
  );
  if (!images.length) return;

  event.preventDefault();
  for (const image of images) void queueUpload(image);
}

function queueUpload(file: File) {
  const item = reactive<UploadRow>({
    uid: ++nextUploadId,
    name: file.name,
    status: "waiting",
    error: "",
  });
  uploadRows.value.push(item);
  pendingUploads.value += 1;

  const task = uploadQueue.then(async () => {
    item.status = "uploading";
    try {
      if (!file.size || file.size > MAX_IMAGE_BYTES) {
        throw new Error("图片不能为空，且单张不能超过 10 MB");
      }
      await MemeArchiveAPI.upload(file);
      item.status = "success";
      archiveChanged = true;
    } catch (error) {
      item.status = "error";
      item.error = error instanceof Error ? error.message : "上传失败，请重试";
      throw error;
    } finally {
      pendingUploads.value -= 1;
      if (pendingUploads.value === 0 && archiveChanged) {
        archiveChanged = false;
        await refreshCreate();
      }
    }
  });
  uploadQueue = task.catch(() => {});
  return task;
}

const previewVisible = ref(false);
const previewTitle = ref("");
const previewUrl = ref("");
const previewLoading = ref(false);
let previewRequest: AbortController | undefined;

function clearPreview() {
  previewRequest?.abort();
  previewRequest = undefined;
  URL.revokeObjectURL(previewUrl.value);
  previewUrl.value = "";
  previewLoading.value = false;
}

async function openPreview(row: MemeListItem) {
  clearPreview();
  const controller = new AbortController();
  previewRequest = controller;
  previewTitle.value = row.filename;
  previewLoading.value = true;
  previewVisible.value = true;
  try {
    const response = await MemeArchiveAPI.original(row.id, controller.signal);
    if (!controller.signal.aborted) previewUrl.value = URL.createObjectURL(response.data);
  } catch {
    // 请求拦截器负责显示失败原因。
  } finally {
    if (previewRequest === controller) previewLoading.value = false;
  }
}

onBeforeUnmount(clearPreview);

const downloading = reactive(new Set<string>());

async function downloadImage(row: MemeListItem) {
  if (downloading.has(row.id)) return;
  downloading.add(row.id);
  try {
    const response = await MemeArchiveAPI.original(row.id);
    download.saveAs(response.data, row.filename);
  } catch {
    // 请求拦截器负责显示失败原因。
  } finally {
    downloading.delete(row.id);
  }
}

async function removeImage(row: MemeListItem) {
  try {
    await ElMessageBox.confirm(`确定删除「${row.filename}」吗？`, "删除吊图", {
      type: "warning",
      confirmButtonText: "删除",
      cancelButtonText: "取消",
    });
    await MemeArchiveAPI.remove(row.id);
    await refreshRemove();
  } catch {
    // 取消删除或请求拦截器已提示错误。
  }
}
</script>

<style scoped>
.thumbnail-button {
  display: inline-flex;
  padding: 0;
  cursor: pointer;
  background: transparent;
  border: 0;
}

.thumbnail {
  width: 56px;
  height: 56px;
  object-fit: contain;
  border-radius: 6px;
}

.upload-results {
  max-height: 240px;
  padding: 0;
  margin: 12px 0 0;
  overflow-y: auto;
  list-style: none;
}

.upload-result {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 4px 12px;
  align-items: center;
  padding: 8px 0;
  border-bottom: 1px solid var(--el-border-color-lighter);
}

.upload-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.upload-error {
  grid-column: 1 / -1;
  color: var(--el-color-danger);
  overflow-wrap: anywhere;
}

.preview-panel {
  display: grid;
  place-items: center;
  min-height: 160px;
}

.preview-image {
  max-width: 100%;
  max-height: 70vh;
  object-fit: contain;
}
</style>
