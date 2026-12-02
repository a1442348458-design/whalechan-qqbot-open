<template>
  <section class="api-profiles">
    <div class="api-toolbar">
      <div>
        <h3>模型与 API</h3>
        <p>保存多套配置，选择首选模型；备用 API 按列表顺序接替。</p>
      </div>
      <ElButton type="primary" plain :disabled="busy || profiles.length >= 20" @click="edit()"
        >添加 API</ElButton
      >
    </div>

    <div class="failover-setting">
      <div>
        <strong>请求失败时自动切换</strong>
        <p>连接异常、超时、限流或空回复时尝试下一套；失败接口暂避 60 秒后重新尝试。</p>
      </div>
      <ElSwitch
        :model-value="autoFailover"
        :disabled="busy"
        @update:model-value="emit('update:autoFailover', Boolean($event))"
      />
    </div>

    <ElEmpty v-if="!profiles.length" description="添加第一套 API，开始配置模型" :image-size="70" />
    <div
      v-for="(profile, index) in profiles"
      :key="profile.id"
      class="api-card"
      :class="{ 'api-card--active': profile.id === activeId }"
    >
      <div class="api-card-head">
        <div class="api-title">
          <strong>{{ profile.name }}</strong>
          <ElTag v-if="profile.id === activeId" size="small">首选</ElTag>
          <ElTag v-if="profile.id === runtimeProfileId" size="small" type="success">最近成功</ElTag>
          <ElTag v-if="!profile.enabled" size="small" type="info">已停用</ElTag>
          <ElTag v-else-if="profile.health === 'cooldown'" size="small" type="warning"
            >冷却中 · {{ profile.retry_after_seconds }} 秒</ElTag
          >
          <ElTag v-else-if="profile.health === 'healthy'" size="small" type="success"
            >连接正常</ElTag
          >
        </div>
        <div class="api-actions">
          <ElButton
            v-if="profile.id !== activeId && profile.enabled"
            link
            type="primary"
            :disabled="busy"
            @click="activate(profile.id)"
            >设为首选</ElButton
          >
          <ElButton link :disabled="busy" @click="emit('test', profile.id)">保存并测试</ElButton>
          <ElButton link :disabled="busy" @click="edit(profile)">编辑</ElButton>
        </div>
      </div>
      <div class="api-model">
        {{ providerNames[profile.provider] }} <span>·</span> {{ profile.model || "待填写模型" }}
      </div>
      <div class="api-address">{{ safeAddress(profile.base_url) || "官方默认地址" }}</div>
      <div v-if="profile.last_error" class="api-error">最近异常：{{ profile.last_error }}</div>
      <div class="api-card-foot">
        <span
          >{{ profile.request_timeout }} 秒超时 ·
          {{ profile.tools_enabled ? "支持工具调用" : "纯文字对话" }} ·
          {{ profile.configured || profile.api_key ? "令牌已设置" : "令牌待设置" }}</span
        >
        <div>
          <ElButton link size="small" :disabled="busy || index === 0" @click="move(index, -1)"
            >上移</ElButton
          >
          <ElButton
            link
            size="small"
            :disabled="busy || index === profiles.length - 1"
            @click="move(index, 1)"
            >下移</ElButton
          >
          <ElButton link size="small" type="danger" :disabled="busy" @click="remove(profile)"
            >删除</ElButton
          >
        </div>
      </div>
    </div>
    <p class="api-note">
      编辑、排序后点击底部「保存配置」生效。「设为首选」会立即保存当前配置。切换模型会重置 AI
      会话记忆。
    </p>

    <ElDialog
      v-model="dialogVisible"
      :title="editingId ? '编辑 API' : '添加 API'"
      width="min(640px, 94vw)"
      append-to-body
    >
      <ElForm label-width="100px">
        <ElFormItem label="配置名称"
          ><ElInput
            v-model="draft.name"
            placeholder="如 Gemini 主线路、DeepSeek 备用"
            maxlength="64"
        /></ElFormItem>
        <ElFormItem label="启用此 API"><ElSwitch v-model="draft.enabled" /></ElFormItem>
        <ElFormItem label="API 协议">
          <ElSelect v-model="draft.provider" class="w-full">
            <ElOption
              v-for="(name, value) in providerNames"
              :key="value"
              :label="name"
              :value="value"
            />
          </ElSelect>
        </ElFormItem>
        <ElFormItem label="模型 ID"
          ><ElInput v-model="draft.model" placeholder="如 gemini-3.5-flash-lite"
        /></ElFormItem>
        <ElFormItem label="接口地址">
          <div class="w-full">
            <ElInput v-model="draft.base_url" :placeholder="endpointHint" @change="parseEndpoint" />
            <p class="api-note">可粘贴完整 Gemini 请求链接，自动提取模型与令牌；也支持基础地址。</p>
          </div>
        </ElFormItem>
        <ElFormItem label="API 令牌"
          ><ElInput
            v-model="draft.api_key"
            type="password"
            show-password
            autocomplete="new-password"
            :placeholder="keyPlaceholder"
        /></ElFormItem>
        <ElFormItem label="请求超时"
          ><ElInputNumber v-model="draft.request_timeout" :min="5" :max="90" /><span class="ml-2"
            >秒</span
          ></ElFormItem
        >
        <ElFormItem label="工具调用"
          ><ElSwitch v-model="draft.tools_enabled" /><span class="ml-2 text-xs text-gray-400"
            >模型不支持工具时关闭</span
          ></ElFormItem
        >
        <ElFormItem label="发送温度"
          ><ElSwitch v-model="draft.use_temperature" /><span class="ml-2 text-xs text-gray-400"
            >模型不支持自定义温度时关闭</span
          ></ElFormItem
        >
        <ElFormItem v-if="draft.use_temperature" label="温度"
          ><ElSlider v-model="draft.temperature" :min="0" :max="2" :step="0.1" show-input
        /></ElFormItem>
      </ElForm>
      <template #footer
        ><ElButton @click="dialogVisible = false">取消</ElButton
        ><ElButton type="primary" @click="saveDraft">应用到配置列表</ElButton></template
      >
    </ElDialog>
  </section>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import type { AiApiProfile } from "@/api/module_qqbot/bot";

const props = defineProps<{
  profiles: AiApiProfile[];
  activeId: string;
  autoFailover: boolean;
  runtimeProfileId?: string;
  busy: boolean;
}>();
const emit = defineEmits<{
  "update:profiles": [AiApiProfile[]];
  "update:activeId": [string];
  "update:autoFailover": [boolean];
  activate: [];
  test: [string];
}>();
const providerNames = {
  openai: "OpenAI 兼容",
  google_genai: "Gemini 原生",
  anthropic: "Anthropic 原生",
};
const defaults = (): AiApiProfile => ({
  id: `api_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 10)}`,
  name: "",
  enabled: true,
  provider: "openai",
  model: "",
  base_url: "",
  api_key: "",
  tools_enabled: true,
  use_temperature: true,
  temperature: 0.7,
  request_timeout: 30,
  configured: false,
  health: "untested",
  last_error: "",
  retry_after_seconds: 0,
});
const draft = reactive<AiApiProfile>(defaults());
const editingId = ref("");
const dialogVisible = ref(false);
const originalKey = ref("");
const keyPlaceholder = computed(() =>
  originalKey.value ? `当前 ${originalKey.value}，留空不修改` : "请输入 API 令牌"
);
const endpointHint = computed(
  () =>
    ({
      openai: "https://api.openai.com/v1",
      google_genai: "https://代理地址/v1beta，或完整 generateContent 链接",
      anthropic: "https://api.anthropic.com",
    })[draft.provider]
);

function safeAddress(value: string) {
  return value.split("?")[0];
}
function edit(profile?: AiApiProfile) {
  editingId.value = profile?.id ?? "";
  originalKey.value = profile?.api_key ?? "";
  Object.assign(draft, defaults(), profile ?? {}, { api_key: "" });
  dialogVisible.value = true;
}
function parseEndpoint() {
  try {
    const url = new URL(draft.base_url.trim());
    const match = url.pathname.match(
      /^(.*)\/(v1beta|v1)\/models\/([^/]+):(?:generateContent|streamGenerateContent)$/
    );
    if (match) {
      draft.provider = "google_genai";
      draft.model = match[3]!;
      if (url.searchParams.get("key")) draft.api_key = url.searchParams.get("key")!;
      draft.base_url = `${url.origin}${match[1]}/${match[2]}`;
    }
  } catch {
    /* 保存时提示无效地址。 */
  }
}
function saveDraft() {
  parseEndpoint();
  if (!draft.name.trim() || !draft.model.trim()) {
    ElMessage.warning("请填写配置名称和模型 ID");
    return;
  }
  if (draft.base_url) {
    try {
      const url = new URL(draft.base_url);
      if (!["http:", "https:"].includes(url.protocol)) throw new Error();
    } catch {
      ElMessage.warning("请填写有效的 HTTP(S) 接口地址");
      return;
    }
  }
  if (draft.enabled && !draft.api_key.trim() && !originalKey.value) {
    ElMessage.warning("请填写 API 令牌");
    return;
  }
  if (!draft.enabled && draft.id === props.activeId) {
    ElMessage.warning("请先选择另一套首选 API，再停用此配置");
    return;
  }
  const item = {
    ...draft,
    name: draft.name.trim(),
    model: draft.model.trim(),
    base_url: draft.base_url.trim(),
    api_key: draft.api_key.trim() || originalKey.value,
  };
  const rows = props.profiles.filter((p) => p.id !== item.id);
  const index = props.profiles.findIndex((p) => p.id === item.id);
  rows.splice(index < 0 ? rows.length : index, 0, item);
  emit("update:profiles", rows);
  if (!props.activeId && item.enabled) emit("update:activeId", item.id);
  dialogVisible.value = false;
}
function activate(id: string) {
  emit("update:activeId", id);
  emit("activate");
}
function move(index: number, delta: number) {
  const rows = [...props.profiles];
  const current = rows[index];
  const target = rows[index + delta];
  if (!current || !target) return;
  [rows[index], rows[index + delta]] = [target, current];
  emit("update:profiles", rows);
}
async function remove(profile: AiApiProfile) {
  try {
    await ElMessageBox.confirm(`删除「${profile.name}」？保存配置后生效。`, "删除 API", {
      type: "warning",
    });
  } catch {
    return;
  }
  const rows = props.profiles.filter((p) => p.id !== profile.id);
  emit("update:profiles", rows);
  if (props.activeId === profile.id) emit("update:activeId", rows.find((p) => p.enabled)?.id ?? "");
}
</script>

<style scoped>
.api-profiles {
  margin: 0 0 24px;
}
.api-toolbar,
.failover-setting,
.api-card-head,
.api-card-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.api-toolbar h3 {
  margin: 0;
  font-size: 16px;
}
.api-toolbar p,
.failover-setting p,
.api-note {
  color: var(--el-text-color-secondary);
  font-size: 12px;
  line-height: 1.7;
  margin: 5px 0;
}
.failover-setting {
  padding: 16px;
  background: var(--el-fill-color-light);
  border-radius: 8px;
  margin: 16px 0;
}
.api-card {
  border: 1px solid var(--el-border-color);
  border-radius: 10px;
  padding: 18px;
  margin: 12px 0;
}
.api-card--active {
  border-color: var(--el-color-primary);
  background: var(--el-color-primary-light-9);
}
.api-title {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.api-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
}
.api-model {
  margin-top: 12px;
  font-size: 13px;
}
.api-model span {
  margin: 0 8px;
  color: var(--el-text-color-placeholder);
}
.api-address {
  color: var(--el-text-color-secondary);
  font-size: 12px;
  overflow-wrap: anywhere;
  margin-top: 6px;
}
.api-error {
  color: var(--el-color-warning);
  font-size: 12px;
  margin-top: 6px;
}
.api-card-foot {
  color: var(--el-text-color-secondary);
  font-size: 12px;
  margin-top: 14px;
  border-top: 1px solid var(--el-border-color-lighter);
  padding-top: 10px;
}
@media (max-width: 600px) {
  .api-card-head,
  .api-card-foot {
    align-items: flex-start;
    flex-direction: column;
  }
}
</style>
