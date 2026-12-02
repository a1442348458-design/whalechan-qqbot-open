<template>
  <div class="fa-full-height broadcast-page">
    <ElCard shadow="never">
      <template #header>
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span>群发消息</span>
          <ElButton v-if="job" size="small" @click="resultVisible = true">
            最近群发：{{ stateLabels[job.state] }} · {{ job.completed }}/{{ job.total }} · 查看详情
          </ElButton>
        </div>
      </template>
      <ElForm label-width="90px">
        <ElFormItem label="消息内容">
          <ElInput
            v-model="text"
            type="textarea"
            :rows="5"
            maxlength="4000"
            show-word-limit
            placeholder="输入消息文字，也可以只选择图片发送"
            :disabled="running || submitting"
          />
        </ElFormItem>
        <ElFormItem label="消息图片">
          <div>
            <ElUpload
              v-model:file-list="imageFiles"
              list-type="picture-card"
              accept=".png,.jpg,.jpeg,.gif,.webp,.bmp"
              multiple
              :auto-upload="false"
              :limit="9"
              :disabled="running || submitting"
              :on-change="changeImage"
              :on-preview="previewImage"
              :on-exceed="imageLimitExceeded"
            >
              <span>选择图片</span>
            </ElUpload>
            <div class="mt-2 text-xs text-gray-400">
              最多9张，单张不超过5MB，总共不超过10MB。支持PNG、JPG、GIF、WEBP、BMP，可预览和移除。
            </div>
          </div>
        </ElFormItem>
        <ElFormItem label="发送范围">
          <ElRadioGroup v-model="scope" :disabled="selectionLocked">
            <ElRadio value="all">全部群聊（{{ groups.length }} 个）</ElRadio>
            <ElRadio value="selected">勾选群聊（{{ selected.length }} 个）</ElRadio>
          </ElRadioGroup>
        </ElFormItem>
        <ElFormItem label="发送间隔">
          <ElInputNumber
            v-model="interval"
            :min="0.5"
            :max="60"
            :step="0.5"
            :disabled="selectionLocked"
          />
          <span class="ml-2">秒</span>
        </ElFormItem>
        <ElFormItem>
          <ElButton
            v-hasPerm="PERM_UPDATE"
            type="primary"
            :loading="submitting"
            :disabled="running || (!text.trim() && !imageFiles.length) || !targetIds.length"
            @click="send"
            >发送到 {{ targetIds.length }} 个群</ElButton
          >
          <ElButton
            v-if="running"
            v-hasPerm="PERM_UPDATE"
            type="danger"
            :loading="cancelling"
            @click="cancel"
            >停止后续发送</ElButton
          >
          <ElButton :loading="loading" :disabled="selectionLocked" @click="loadGroups"
            >刷新群列表</ElButton
          >
        </ElFormItem>
      </ElForm>
      <ElDivider content-position="left">接收群聊</ElDivider>
      <div class="recipient-shortcuts">
        <ElButton
          :disabled="selectionLocked || !previousIds.length"
          @click="applyGroupSelection(previousIds)"
        >
          复用上次群聊（{{ previousIds.length }}）
        </ElButton>
        <ElSelect
          v-model="presetName"
          placeholder="选择固定群组合"
          clearable
          class="preset-select"
          :disabled="selectionLocked"
        >
          <ElOption
            v-for="preset in presets"
            :key="preset.name"
            :label="`${preset.name}（${preset.ids.length} 个群）`"
            :value="preset.name"
          />
        </ElSelect>
        <ElButton
          :disabled="selectionLocked || !currentPreset"
          @click="applyGroupSelection(currentPreset!.ids)"
          >应用组合</ElButton
        >
        <ElButton :disabled="selectionLocked || !targetIds.length" @click="savePreset"
          >保存当前组合</ElButton
        >
        <ElButton
          type="danger"
          plain
          :disabled="selectionLocked || !currentPreset"
          @click="deletePreset"
          >删除组合</ElButton
        >
        <span class="text-xs text-gray-400">组合保存在当前浏览器</span>
      </div>
      <ElInput
        v-model="keyword"
        placeholder="筛选群名称或群号（全部群聊模式下仍发送到全部群）"
        clearable
        class="mb-3"
      />
      <div v-if="scope === 'selected'" class="mb-3 flex flex-wrap items-center gap-2">
        <ElButton
          :disabled="selectionLocked || !filteredGroups.length"
          @click="selectVisibleGroups(false)"
        >
          全选当前结果
        </ElButton>
        <ElButton
          :disabled="selectionLocked || !filteredGroups.length"
          @click="selectVisibleGroups(true)"
        >
          反选当前结果
        </ElButton>
        <ElButton :disabled="selectionLocked || !selected.length" @click="clearGroupSelection"
          >清空选择</ElButton
        >
        <span class="text-xs text-gray-400"
          >当前 {{ filteredGroups.length }} 个群，已选
          {{ selected.length }} 个；反选保留其他筛选结果中的选择</span
        >
      </div>
      <ElTable
        ref="groupTableRef"
        v-loading="loading"
        :data="filteredGroups"
        row-key="group_id"
        border
        max-height="350"
        @selection-change="changeSelection"
      >
        <ElTableColumn
          type="selection"
          :reserve-selection="true"
          :selectable="() => scope === 'selected' && !selectionLocked"
          width="48"
        />
        <ElTableColumn prop="group_name" label="群名称" min-width="160" />
        <ElTableColumn prop="group_id" label="群号" width="160" />
        <ElTableColumn prop="member_count" label="成员数" width="100" />
      </ElTable>
    </ElCard>
    <ElDialog v-model="resultVisible" title="最近群发结果" width="min(960px, 94vw)" append-to-body>
      <template v-if="job">
        <div class="mb-3">任务状态：{{ stateLabels[job.state] }}</div>
        <ElButton size="small" class="mb-3" @click="poll">刷新任务状态</ElButton>
        <ElProgress :percentage="job.total ? Math.round((job.completed / job.total) * 100) : 0" />
        <div class="my-3">
          已处理 {{ job.completed }}/{{ job.total }}，成功 {{ job.success }}，失败 {{ job.failed }}
          <span v-if="job.image_count" class="ml-3">每条消息包含 {{ job.image_count }} 张图片</span>
        </div>
        <ElTable :data="job.results" border max-height="400">
          <ElTableColumn prop="group_name" label="群名称" min-width="160" />
          <ElTableColumn prop="group_id" label="群号" width="160" />
          <ElTableColumn label="结果" width="110"
            ><template #default="{ row }">{{
              stateLabels[row.state] || row.state
            }}</template></ElTableColumn
          >
          <ElTableColumn prop="error" label="失败原因" min-width="200" show-overflow-tooltip />
        </ElTable>
      </template>
      <template #footer>
        <ElButton
          v-if="running"
          v-hasPerm="PERM_UPDATE"
          type="danger"
          :loading="cancelling"
          @click="cancel"
          >停止后续发送</ElButton
        >
        <ElButton @click="resultVisible = false">关闭</ElButton>
      </template>
    </ElDialog>
    <ElDialog v-model="imagePreviewVisible" title="图片预览" width="min(800px, 92vw)">
      <ElImage :src="imagePreviewUrl" fit="contain" style="width: 100%; max-height: 70vh" />
    </ElDialog>
  </div>
</template>

<script setup lang="ts">
import { useStorage } from "@vueuse/core";
import { ElMessage, ElMessageBox } from "element-plus";
import type { TableInstance, UploadFile, UploadUserFile } from "element-plus";
import BroadcastAPI, { type BroadcastJob } from "@/api/module_qqbot/broadcast";
import SubscriptionAPI, { type QqBotGroup } from "@/api/module_qqbot/subscription";

defineOptions({ name: "QqBotBroadcast", inheritAttrs: false });
const PERM_UPDATE = "module_qqbot:bot:update";
const text = ref("");
const imageFiles = ref<UploadUserFile[]>([]);
const imagePreviewVisible = ref(false);
const imagePreviewUrl = ref("");
const interval = ref(1);
const scope = ref("all");
const keyword = ref("");
const groups = ref<QqBotGroup[]>([]);
const groupTableRef = ref<TableInstance>();
const selected = ref<number[]>([]);
const job = ref<BroadcastJob | null>(null);
const resultVisible = ref(false);
const lastTargets = useStorage<number[]>("qqbot-broadcast-last-targets", []);
const presets = useStorage<{ name: string; ids: number[] }[]>("qqbot-broadcast-presets", []);
const presetName = ref("");
const currentPreset = computed(() => presets.value.find((item) => item.name === presetName.value));
const previousIds = computed(
  () => job.value?.results?.map((item) => item.group_id) || lastTargets.value
);
const loading = ref(false);
const submitting = ref(false);
const cancelling = ref(false);
const pollingFailed = ref(false);
const running = computed(() => job.value?.state === "running");
const selectionLocked = computed(() => running.value || loading.value || submitting.value);
const filteredGroups = computed(() =>
  groups.value.filter((g) =>
    `${g.group_name} ${g.group_id}`.toLowerCase().includes(keyword.value.trim().toLowerCase())
  )
);
const targetIds = computed(() =>
  scope.value === "all" ? groups.value.map((g) => g.group_id) : selected.value
);
const stateLabels: Record<string, string> = {
  running: "发送中",
  completed: "已完成",
  cancelled: "已取消",
  pending: "等待发送",
  success: "成功",
  failed: "失败",
};
let timer: ReturnType<typeof setTimeout> | undefined;
let active = false;

function imageLimitExceeded() {
  ElMessage.warning("最多选择9张图片");
}

function changeImage(file: UploadFile) {
  const raw = file.raw;
  let error = "";
  if (!raw || !/\.(png|jpe?g|gif|webp|bmp)$/i.test(raw.name)) {
    error = "仅支持PNG、JPG、GIF、WEBP、BMP图片";
  } else if (!raw.size || raw.size > 5 * 1024 * 1024) {
    error = "单张图片须大于0且不超过5MB";
  } else if (
    imageFiles.value.reduce((total, item) => total + (item.raw?.size || 0), 0) >
    10 * 1024 * 1024
  ) {
    error = "图片总大小不能超过10MB";
  }
  if (error) {
    imageFiles.value = imageFiles.value.filter((item) => item.uid !== file.uid);
    if (file.url?.startsWith("blob:")) URL.revokeObjectURL(file.url);
    ElMessage.warning(error);
  }
}

function previewImage(file: UploadFile) {
  imagePreviewUrl.value = file.url || "";
  imagePreviewVisible.value = Boolean(file.url);
}

function changeSelection(rows: QqBotGroup[]) {
  selected.value = rows.map((g) => g.group_id);
}

function selectVisibleGroups(invert: boolean) {
  const table = groupTableRef.value;
  if (!table || selectionLocked.value || scope.value !== "selected") return;
  const before = new Set(selected.value);
  for (const group of filteredGroups.value) {
    table.toggleRowSelection(group, !invert || !before.has(group.group_id));
  }
}

function clearGroupSelection() {
  if (selectionLocked.value) return;
  groupTableRef.value?.clearSelection();
}

async function applyGroupSelection(ids: number[]) {
  if (selectionLocked.value) return;
  scope.value = "selected";
  keyword.value = "";
  await nextTick();
  const wanted = new Set(ids);
  const available = groups.value.filter((group) => wanted.has(group.group_id));
  groupTableRef.value?.clearSelection();
  for (const group of available) {
    groupTableRef.value?.toggleRowSelection(group, true);
  }
  if (available.length < wanted.size) {
    ElMessage.warning(`已跳过 ${wanted.size - available.length} 个不在当前群列表中的群`);
  }
}

async function savePreset() {
  if (selectionLocked.value || !targetIds.value.length) return;
  const ids = [...targetIds.value];
  try {
    const { value } = await ElMessageBox.prompt(
      "为当前群聊组合命名，同名组合将被覆盖",
      "保存群组合",
      {
        inputValue: presetName.value,
        inputValidator: (value) =>
          (Boolean(value?.trim()) && value.trim().length <= 40) || "请输入 1–40 字的组合名称",
        confirmButtonText: "保存",
        cancelButtonText: "取消",
      }
    );
    const name = value.trim();
    presets.value = [...presets.value.filter((item) => item.name !== name), { name, ids }];
    presetName.value = name;
    ElMessage.success("群组合已保存");
  } catch {
    /* 取消时保留现有组合。 */
  }
}

async function deletePreset() {
  if (selectionLocked.value || !currentPreset.value) return;
  const name = currentPreset.value.name;
  try {
    await ElMessageBox.confirm(`删除群组合“${name}”？`, "删除群组合", { type: "warning" });
    presets.value = presets.value.filter((item) => item.name !== name);
    presetName.value = "";
  } catch {
    /* 取消删除。 */
  }
}

async function loadGroups() {
  loading.value = true;
  try {
    const previousSelection = new Set(selected.value);
    const res = await SubscriptionAPI.getGroups();
    groups.value = res.data.data || [];
    await nextTick();
    // 按群号恢复新列表中的有效选择，避免 reserve-selection 保留已退出的群。
    groupTableRef.value?.clearSelection();
    for (const group of groups.value) {
      if (previousSelection.has(group.group_id)) {
        groupTableRef.value?.toggleRowSelection(group, true, true);
      }
    }
  } finally {
    loading.value = false;
  }
}

async function poll() {
  clearTimeout(timer);
  pollingFailed.value = false;
  try {
    const res = await BroadcastAPI.status();
    if (active) job.value = res.data.data;
  } catch {
    // 请求层已经展示错误；保留现有进度，允许手动恢复查询。
    pollingFailed.value = true;
  } finally {
    if (active && running.value && !pollingFailed.value)
      timer = setTimeout(() => void poll(), 1500);
  }
}

async function send() {
  const ids = [...targetIds.value];
  const message = text.value.trim();
  const files = imageFiles.value.flatMap((file) => (file.raw ? [file.raw] : []));
  if (selectionLocked.value || !ids.length || (!message && !files.length)) return;
  const seconds = interval.value;
  submitting.value = true;
  try {
    try {
      await ElMessageBox.confirm(
        `即将向 ${ids.length} 个群发送以下消息：\n\n${message}${files.length ? `\n\n附带 ${files.length} 张图片，按选择顺序发送。` : ""}`,
        "确认群发",
        {
          confirmButtonText: "开始发送",
          cancelButtonText: "取消",
          type: "warning",
          customStyle: { whiteSpace: "pre-wrap" },
        }
      );
    } catch {
      return;
    }
    const res = await BroadcastAPI.start({
      text: message,
      group_ids: ids,
      interval: seconds,
      images: files,
    });
    job.value = res.data.data;
    resultVisible.value = true;
    lastTargets.value = ids;
    ElMessage.success("群发任务已开始");
    void poll();
  } finally {
    submitting.value = false;
  }
}

async function cancel() {
  cancelling.value = true;
  try {
    const res = await BroadcastAPI.cancel();
    job.value = res.data.data;
  } finally {
    cancelling.value = false;
  }
}

function activate() {
  if (active) return;
  active = true;
  void loadGroups();
  void poll();
}
function deactivate() {
  active = false;
  clearTimeout(timer);
}
onMounted(activate);
onActivated(activate);
onDeactivated(deactivate);
onBeforeUnmount(deactivate);
</script>

<style scoped>
.broadcast-page {
  padding-top: 12px;
  overflow-y: auto;
}
.recipient-shortcuts {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin-bottom: 16px;
}
.recipient-shortcuts :deep(.el-button + .el-button) {
  margin-left: 0;
}
.preset-select {
  width: 240px;
  max-width: 100%;
}
</style>
