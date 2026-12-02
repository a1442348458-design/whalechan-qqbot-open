<template>
  <ElDialog
    v-model="visible"
    title="Petpet 合成测试"
    class="petpet-test-dialog"
    top="3vh"
    append-to-body
    width="min(1100px, 95vw)"
    :close-on-click-modal="!busy"
    :close-on-press-escape="!busy"
    :show-close="!busy"
    destroy-on-close
  >
    <ElAlert
      title="单头像位固定使用目标；多头像位按模板分配 FROM（发起者）和 TO（目标），重复 TO 均使用目标头像。"
      type="info"
      :closable="false"
      show-icon
    />
    <ElAlert
      v-if="selected?.meaning"
      :title="selected.meaning"
      :description="[selected.usage, selected.avatar_rule].filter(Boolean).join('；')"
      type="success"
      :closable="false"
      class="meaning-hint"
    />
    <div class="workspace">
      <section class="settings">
        <ElForm label-position="top" @submit.prevent="generate">
          <ElFormItem label="表情模板">
            <ElSelect
              v-model="template"
              filterable
              placeholder="搜索中文别名或英文名称"
              class="w-full"
              :disabled="busy"
            >
              <ElOption
                v-for="item in templates"
                :key="item.key"
                :value="item.key"
                :label="`${item.aliases.join(' / ') || item.key} · ${item.key}`"
              />
            </ElSelect>
            <div v-if="selected" class="template-info">
              <ElTag size="small">{{ selected.type === "GIF" ? "动态 GIF" : "静态图片" }}</ElTag>
              <span>{{ selected.avatar_count }} 个头像位</span>
              <ElButton
                v-if="template !== 'roll' && templates.some((item) => item.key === 'roll')"
                link
                type="primary"
                :disabled="busy"
                @click="template = 'roll'"
                >测试「滚」</ElButton
              >
            </div>
          </ElFormItem>
          <div class="avatars">
            <div v-for="(avatar, index) in avatars" :key="index" class="avatar-card">
              <strong>{{ index === 0 ? "发起者 · FROM" : "被@的人 · TO" }}</strong>
              <img
                v-if="avatar.preview"
                :src="avatar.preview"
                :alt="index === 0 ? '发起者头像' : '目标头像'"
                class="avatar-preview"
              />
              <div class="qq-avatar-input">
                <ElInput
                  v-model="avatar.qq"
                  inputmode="numeric"
                  maxlength="12"
                  :aria-label="index === 0 ? '发起者QQ号' : '目标QQ号'"
                  placeholder="填写 QQ 号"
                  :disabled="busy"
                  @keydown.enter.prevent="loadQqAvatar(index)"
                />
                <ElButton
                  :loading="loadingAvatar === index"
                  :disabled="busy"
                  @click="loadQqAvatar(index)"
                  >获取头像</ElButton
                >
              </div>
              <span class="avatar-filename">{{ avatar.filename }}</span>
              <label class="upload-label">
                替换本地头像
                <input
                  type="file"
                  accept="image/png,image/jpeg,image/webp,image/gif,image/bmp"
                  :disabled="busy"
                  :aria-label="index === 0 ? '替换发起者头像' : '替换目标头像'"
                  @change="changeAvatar($event, index)"
                />
              </label>
            </div>
          </div>
          <div class="avatar-actions">
            <ElButton :disabled="busy || loading" @click="swapAvatars">交换两张头像</ElButton>
            <ElButton :disabled="busy || loading" @click="resetAvatars">恢复预置头像</ElButton>
          </div>
          <p class="hint">
            可填写 QQ 号或上传图片；直接合成时会自动获取所填 QQ 的头像。每张图片最大 5 MB。
          </p>
          <ElFormItem label="文字参数（可选，多个参数用空格分隔）">
            <ElInput
              v-model="text"
              placeholder="使用模板默认文字时留空"
              maxlength="500"
              :disabled="busy"
            />
          </ElFormItem>
        </ElForm>
      </section>
      <section v-loading="generating" class="result-panel" aria-live="polite">
        <div class="result-header">
          <strong>{{ result ? `合成结果 · ${result.template}` : "合成预览" }}</strong>
          <ElButton
            v-if="result"
            tag="a"
            type="primary"
            plain
            :href="result.data_url"
            :download="result.filename"
            >保存到本地</ElButton
          >
        </div>
        <div v-if="result" class="result-image">
          <img :src="result.data_url" alt="Petpet 合成结果" />
        </div>
        <ElEmpty v-else description="头像已备好，选择模板后点击「一键合成」" />
        <p v-if="result" class="hint">GIF 会自动循环播放。合成结果仅在本页展示，不会发到 QQ。</p>
      </section>
    </div>
    <template #footer>
      <ElButton :disabled="busy" @click="visible = false">关闭</ElButton>
      <ElButton
        type="primary"
        size="large"
        @click="generate"
        :loading="generating"
        :disabled="busy || !template || loading || !avatars[1]?.preview"
        >一键合成</ElButton
      >
    </template>
  </ElDialog>
</template>
<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { PetpetAPI, type PetpetResult, type PetpetTemplate } from "@/api/module_qqbot/petpet";

defineOptions({ name: "PetpetTestDialog" });
const visible = defineModel<boolean>({ default: false });
const props = defineProps<{
  templates: PetpetTemplate[];
  defaultAvatars: { from: string; to: string };
  initialTemplate: string;
}>();

interface TestAvatar {
  preview: string;
  filename: string;
  file?: File;
  qq?: string;
  loadedQq?: string;
}
const avatars = ref<TestAvatar[]>([
  { preview: "", filename: "预置头像 A" },
  { preview: "", filename: "预置头像 B" },
]);
const defaults = computed(() => props.defaultAvatars);
const templates = computed(() => props.templates);
const template = ref("roll");
const text = ref("");
const result = ref<PetpetResult | null>(null);
const loading = computed(() => !props.defaultAvatars.to);
const generating = ref(false);
const loadingAvatar = ref<number | null>(null);
const busy = computed(() => generating.value || loadingAvatar.value !== null);
const selected = computed(() => templates.value.find((item) => item.key === template.value));

function resetAvatars() {
  avatars.value = [
    { preview: defaults.value.from, filename: "预置头像 A" },
    { preview: defaults.value.to, filename: "预置头像 B" },
  ];
}

function swapAvatars() {
  avatars.value.reverse();
}

async function loadQqAvatar(index: number): Promise<boolean> {
  if (loadingAvatar.value !== null) return false;
  const avatar = avatars.value[index]!;
  const qq = avatar.qq?.trim() || "";
  if (!/^[1-9]\d{4,11}$/.test(qq)) {
    ElMessage.warning("请填写有效的 QQ 号（5–12 位数字）");
    return false;
  }
  loadingAvatar.value = index;
  try {
    const { data } = await PetpetAPI.avatar(qq);
    avatars.value[index] = { ...data.data, preview: data.data.data_url, qq, loadedQq: qq };
    return true;
  } catch {
    ElMessage.error("获取 QQ 头像失败，请检查 QQ 号后重试");
    return false;
  } finally {
    loadingAvatar.value = null;
  }
}

async function changeAvatar(event: Event, index: number) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file) return;
  if (!file.type.startsWith("image/") || file.size > 5 * 1024 * 1024) {
    ElMessage.warning("请选择不超过 5 MB 的图片");
    return;
  }
  const reader = new FileReader();
  reader.onload = () => {
    avatars.value[index] = { preview: String(reader.result), filename: file.name, file };
  };
  reader.onerror = () => ElMessage.error("读取头像失败，请重新选择");
  reader.readAsDataURL(file);
}

async function generate() {
  if (!template.value || busy.value || loading.value) return;
  generating.value = true;
  result.value = null;
  try {
    for (const [index, avatar] of avatars.value.entries()) {
      if (avatar.qq?.trim() && avatar.qq.trim() !== avatar.loadedQq) {
        if (!(await loadQqAvatar(index))) return;
      }
    }
    const data = new FormData();
    data.append("template", template.value);
    data.append("text", text.value);
    // 预置头像也提交实际图片，交换后仍与界面展示一致。
    for (const [index, avatar] of avatars.value.entries()) {
      const file = avatar.file || (await (await fetch(avatar.preview)).blob());
      data.append(index === 0 ? "from_avatar" : "to_avatar", file, avatar.filename);
    }
    result.value = (await PetpetAPI.render(data)).data.data;
  } catch {
    ElMessage.error("合成失败，请检查头像或更换模板后重试");
  } finally {
    generating.value = false;
  }
}

watch(
  visible,
  (open) => {
    if (open) {
      template.value = props.initialTemplate || templates.value[0]?.key || "";
      text.value = "";
      result.value = null;
      resetAvatars();
    }
  },
  { immediate: true }
);
</script>
<style scoped lang="scss">
:global(.petpet-test-dialog) {
  display: flex;
  flex-direction: column;
  max-height: 94dvh;
  margin-bottom: 0;
}

:global(.petpet-test-dialog .el-dialog__body) {
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
}

:global(.petpet-test-dialog .el-dialog__header),
:global(.petpet-test-dialog .el-dialog__footer) {
  flex-shrink: 0;
}

.qq-avatar-input {
  display: flex;
  gap: 6px;
  width: 100%;
}

.meaning-hint {
  margin-top: 8px;
}

.petpet-page {
  padding: 16px;
}

.page-header,
.result-header,
.template-info,
.avatar-actions {
  display: flex;
  gap: 12px;
  align-items: center;
}

.page-header,
.result-header {
  justify-content: space-between;
}

h2 {
  margin: 0;
  font-size: 20px;
}

.page-header p,
.hint {
  margin: 8px 0;
  font-size: 13px;
  color: var(--el-text-color-secondary);
}

.workspace {
  display: grid;
  grid-template-columns: minmax(320px, 460px) minmax(0, 1fr);
  gap: 16px;
  margin-top: 12px;
}

.template-info {
  margin-top: 8px;
  font-size: 12px;
}

.avatars {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.avatar-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
  align-items: center;
  padding: 10px 8px;
  font-size: 13px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
}

.avatar-preview {
  width: 64px;
  height: 64px;
  object-fit: cover;
  border-radius: 12px;
}

.avatar-filename {
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  color: var(--el-text-color-secondary);
  white-space: nowrap;
}

.upload-label {
  position: relative;
  color: var(--el-color-primary);
  cursor: pointer;
}

.upload-label input {
  position: absolute;
  inset: 0;
  width: 100%;
  cursor: pointer;
  opacity: 0;
}

.upload-label:focus-within {
  outline: 2px solid var(--el-color-primary);
  outline-offset: 3px;
}

.avatar-actions {
  flex-wrap: wrap;
  margin-top: 12px;
}

.result-panel {
  min-height: 240px;
  align-self: start;
  padding: 20px;
  background: var(--el-fill-color-light);
  border-radius: 12px;
}

.result-header a {
  font-size: 13px;
  color: var(--el-color-primary);
}

.result-image {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 160px;
  padding: 12px 0;
}

.result-image img {
  max-width: 100%;
  max-height: min(40dvh, 360px);
  object-fit: contain;
}
@media (width <= 900px) {
  .workspace {
    grid-template-columns: 1fr;
  }
}
</style>
