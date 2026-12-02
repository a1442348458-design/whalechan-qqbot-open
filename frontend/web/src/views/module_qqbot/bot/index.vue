<!-- QQ 机器人配置：基础信息 + 自动回复 + AI 人格 + AI 聊天 -->
<template>
  <div class="fa-full-height bot-config-scroll">
    <ElCard class="bot-config-card" shadow="never">
      <template #header>
        <div class="flex items-center justify-between">
          <span>机器人配置</span>
          <ElTag v-if="config.configured" type="success" size="small">已配置令牌</ElTag>
          <ElTag v-else type="warning" size="small">未配置令牌</ElTag>
        </div>
      </template>

      <ElTabs v-model="activeTab">
        <ElTabPane label="基础与聊天" name="chat" />
        <ElTabPane label="图片生成 API" name="image" />
      </ElTabs>

      <ElForm
        v-show="activeTab === 'chat'"
        v-loading="loading"
        label-width="110px"
        label-suffix=":"
        class="bot-form max-w-[860px]"
      >
        <ElDivider content-position="left">基础信息</ElDivider>

        <ElFormItem label="机器人名字">
          <ElInput v-model="form.bot_name" placeholder="WhaleChan" clearable />
        </ElFormItem>

        <ElFormItem label="机器人 QQ">
          <div class="w-full">
            <ElInputNumber
              :model-value="botDisplayQq"
              :min="0"
              :precision="0"
              :controls="false"
              class="w-full input-left"
              disabled
            />
            <div class="mt-1 text-xs text-gray-400">由系统自动识别，不可修改</div>
          </div>
        </ElFormItem>

        <ElFormItem label="主人 QQ">
          <div class="w-full">
            <ElInputNumber
              v-model="form.owner_qq"
              :min="0"
              :precision="0"
              :controls="false"
              class="w-full input-left"
              placeholder="主人 QQ 号（留空表示未设置）"
            />
            <div class="mt-1 text-xs text-gray-400">
              AI 会根据此 QQ 号识别主人身份；群聊触发规则与普通用户一致
            </div>
          </div>
        </ElFormItem>

        <ElFormItem label="概率自动回复">
          <div class="w-full">
            <ElSlider v-model="form.auto_reply_probability" :min="0" :max="1" :step="0.01" />
            <div class="text-right text-xs text-gray-400">{{ percent }}</div>
            <div class="mt-1 text-xs text-gray-400">
              群聊中未被 @ 时，AI 按此概率自动冒泡回复（0 = 关闭）；由
              <ElLink type="primary" underline="hover" @click="goPluginList"
                >「AI 概率自动回复」插件</ElLink
              >
              执行，开关与黑/白名单在该插件配置。
            </div>
          </div>
        </ElFormItem>

        <ElDivider content-position="left">AI 人格</ElDivider>

        <div class="persona-section">
          <div
            v-for="p in personas"
            :key="p.id"
            class="persona-item"
            :class="{ 'persona-item--active': p.is_active }"
          >
            <div class="flex items-center justify-between">
              <div class="flex items-center gap-2">
                <span class="font-medium">{{ p.name }}</span>
                <ElTag v-if="p.is_active" type="success" size="small">当前启用</ElTag>
              </div>
              <div class="flex items-center gap-1">
                <ElButton
                  v-if="!p.is_active"
                  link
                  type="primary"
                  size="small"
                  @click="handleActivatePersona(p)"
                  >启用</ElButton
                >
                <ElButton link type="primary" size="small" @click="openPersonaDialog(p)"
                  >编辑</ElButton
                >
                <ElButton link type="danger" size="small" @click="handleDeletePersona(p)"
                  >删除</ElButton
                >
              </div>
            </div>
            <div class="persona-prompt">{{ p.prompt }}</div>
          </div>
          <ElButton type="primary" plain @click="openPersonaDialog()">+ 新建人格</ElButton>
        </div>

        <ElDivider content-position="left">AI 聊天</ElDivider>

        <ElFormItem label="启用 AI">
          <ElSwitch v-model="form.enabled" />
          <span class="ml-2 text-xs text-gray-400">关闭后 @机器人、概率自动回复均不生效</span>
        </ElFormItem>

        <AiApiProfiles
          v-model:profiles="apiProfiles"
          v-model:active-id="activeProfileId"
          v-model:auto-failover="autoFailover"
          :runtime-profile-id="config.runtime_profile_id"
          :busy="saving || testing"
          @activate="handleSave"
          @test="handleTestProfile"
        />

        <ElFormItem label="上下文条数">
          <div class="w-full">
            <ElInputNumber
              v-model="form.context_message_count"
              :min="0"
              :max="100"
              :precision="0"
              :controls="false"
              class="w-full input-left"
            />
            <div class="mt-1 text-xs text-gray-400">
              触发 AI 时携带最近 N 条聊天记录作为上下文（0 = 关闭）：AI
              的记忆只含与它的对话，带上群聊背景可避免接不上话茬
            </div>
          </div>
        </ElFormItem>

        <ElFormItem label="超时时间">
          <div class="w-full">
            <ElInputNumber
              v-model="form.ai_timeout"
              :min="10"
              :max="600"
              :precision="0"
              :controls="false"
              class="w-full input-left"
            />
            <div class="mt-1 text-xs text-gray-400">
              单次 AI 对话最长等待秒数（默认 180 秒 = 3 分钟）
            </div>
          </div>
        </ElFormItem>
      </ElForm>

      <ImageEditProfiles v-show="activeTab === 'image'" />

      <div v-if="activeTab === 'chat' && config.updated_time" class="text-xs text-gray-400">
        最近更新：{{ config.updated_time }}
      </div>
    </ElCard>

    <!-- 固定底部操作栏 -->
    <div v-if="activeTab === 'chat'" class="bot-config-actions">
      <ElButton type="primary" :loading="saving" @click="handleSave">保存配置</ElButton>
      <ElButton :loading="testing" @click="handleTestAi">保存并测试</ElButton>
    </div>

    <!-- 人格编辑弹窗 -->
    <ElDialog
      v-model="personaDialogVisible"
      :title="personaDialogTitle"
      width="640px"
      destroy-on-close
    >
      <ElForm label-width="80px" label-suffix=":">
        <ElFormItem label="人格名称">
          <ElInput v-model="personaForm.name" placeholder="如：大肥鱼" maxlength="64" clearable />
        </ElFormItem>
        <ElFormItem label="人格文案">
          <ElInput
            v-model="personaForm.prompt"
            type="textarea"
            :rows="12"
            maxlength="20000"
            show-word-limit
            placeholder="人格描述（系统提示词），支持 {bot_name} 占位符"
          />
        </ElFormItem>
      </ElForm>
      <template #footer>
        <ElButton @click="personaDialogVisible = false">取消</ElButton>
        <ElButton type="primary" :loading="savingPersona" @click="handleSavePersona">保存</ElButton>
      </template>
    </ElDialog>
  </div>
</template>

<script setup lang="ts">
import { ElMessage, ElMessageBox } from "element-plus";
import { useRouter } from "vue-router";
import AiApiProfiles from "./components/AiApiProfiles.vue";
import ImageEditProfiles from "./components/ImageEditProfiles.vue";
import BotAPI, {
  type AiApiProfile,
  type QqBotAiConfig,
  type QqBotPersona,
  type QqBotStatus,
} from "@/api/module_qqbot/bot";

defineOptions({
  name: "QqBotManage",
  inheritAttrs: false,
});

const router = useRouter();

/** 跳转到「插件列表」页（概率自动回复的开关与黑/白名单由 ai_auto_reply 插件管理） */
function goPluginList() {
  router.push("/qqbot/plugin");
}

const activeTab = ref("chat");
const loading = ref(false);
const saving = ref(false);
const testing = ref(false);
const apiProfiles = ref<AiApiProfile[]>([]);
const activeProfileId = ref("");
const autoFailover = ref(true);

const config = ref<QqBotAiConfig>({
  bot_name: "WhaleChan",
  bot_qq: 0,
  owner_qq: 0,
  auto_reply_probability: 0.05,
  context_message_count: 20,
  enabled: false,
  provider: "openai" as QqBotAiConfig["provider"],
  tools_enabled: true,
  use_temperature: true,
  model: "",
  base_url: "",
  api_key: "",
  temperature: 0.7,
  ai_timeout: 180,
  system_prompt: "",
  configured: false,
});

const status = ref<QqBotStatus>({
  enabled: false,
  started: false,
  self_id: 0,
  plugin_dir: "",
  plugin_total: 0,
  plugin_enabled: 0,
  tool_total: 0,
  command_total: 0,
  ai_enabled: false,
  ai_configured: false,
});

const form = reactive({
  bot_name: "WhaleChan",
  owner_qq: undefined as number | undefined,
  auto_reply_probability: 0.05,
  enabled: false,
  provider: "openai" as QqBotAiConfig["provider"],
  tools_enabled: true,
  use_temperature: true,
  model: "",
  base_url: "",
  api_key: "",
  temperature: 0.7,
  context_message_count: 20,
  ai_timeout: 180,
});

// ============ AI 人格预设 ============
const personas = ref<QqBotPersona[]>([]);
const personaDialogVisible = ref(false);
const savingPersona = ref(false);
const personaDialogTitle = ref("新建人格");
const personaForm = reactive({
  id: 0,
  name: "",
  prompt: "",
});

/** 概率自动回复的百分比展示（0.05 → 5%） */
const percent = computed(() => `${Math.round((form.auto_reply_probability || 0) * 100)}%`);
/** 机器人 QQ：优先系统识别的 self_id，否则展示配置值；0 视为空 */
const botDisplayQq = computed(() => status.value.self_id || config.value.bot_qq || undefined);

async function loadStatus() {
  const res = await BotAPI.getStatus();
  if (res.data?.data) status.value = res.data.data;
}

async function loadConfig() {
  loading.value = true;
  try {
    const cfg = (await BotAPI.getAiConfig()).data?.data;
    if (cfg) {
      config.value = cfg;
      apiProfiles.value = cfg.api_profiles ?? [];
      activeProfileId.value = cfg.active_profile_id ?? "";
      autoFailover.value = cfg.auto_failover ?? true;
      Object.assign(form, {
        bot_name: cfg.bot_name || "WhaleChan",
        owner_qq: cfg.owner_qq && cfg.owner_qq > 0 ? cfg.owner_qq : undefined,
        auto_reply_probability: cfg.auto_reply_probability ?? 0.05,
        enabled: cfg.enabled,
        provider: cfg.provider ?? "openai",
        tools_enabled: cfg.tools_enabled ?? true,
        use_temperature: cfg.use_temperature ?? true,
        model: cfg.model,
        base_url: cfg.base_url,
        api_key: "",
        temperature: cfg.temperature ?? 0.7,
        context_message_count: cfg.context_message_count ?? 20,
        ai_timeout: cfg.ai_timeout ?? 180,
      });
    }
  } finally {
    loading.value = false;
  }
}

async function handleSave() {
  saving.value = true;
  try {
    const payload: Record<string, unknown> = {
      bot_name: form.bot_name,
      owner_qq: form.owner_qq ?? 0,
      auto_reply_probability: form.auto_reply_probability,
      enabled: form.enabled,
      api_profiles: apiProfiles.value,
      active_profile_id: activeProfileId.value,
      auto_failover: autoFailover.value,
      context_message_count: form.context_message_count,
      ai_timeout: form.ai_timeout,
    };
    await BotAPI.saveAiConfig(payload);
    await loadConfig();
  } finally {
    saving.value = false;
  }
}

async function handleTestAi() {
  testing.value = true;
  try {
    await handleSave();
    const result = (await BotAPI.testAi()).data?.data;
    await loadConfig();
    if (result?.ok) {
      await ElMessageBox.alert(result.reply || "（模型无回复内容）", "✅ 连通测试成功", {
        confirmButtonText: "关闭",
      });
    } else {
      await ElMessageBox.alert(result?.error || "未知错误", "❌ 连通测试失败", {
        type: "error",
        confirmButtonText: "关闭",
      });
    }
  } finally {
    testing.value = false;
  }
}

async function handleTestProfile(id: string) {
  testing.value = true;
  try {
    await handleSave();
    const result = (await BotAPI.testAi("你好，请用一句话自我介绍", id)).data?.data;
    await loadConfig();
    await ElMessageBox.alert(
      result?.ok ? result.reply || "（模型无回复内容）" : result?.error || "测试失败",
      "单个 API 测试",
      { type: result?.ok ? "success" : "error" }
    );
  } finally {
    testing.value = false;
  }
}

// ============ 人格预设操作 ============

async function loadPersonas() {
  const res = await BotAPI.listPersonas();
  personas.value = res.data?.data || [];
}

function openPersonaDialog(p?: QqBotPersona) {
  personaDialogTitle.value = p ? "编辑人格" : "新建人格";
  personaForm.id = p?.id ?? 0;
  personaForm.name = p?.name ?? "";
  personaForm.prompt = p?.prompt ?? "";
  personaDialogVisible.value = true;
}

async function handleSavePersona() {
  if (!personaForm.name.trim() || !personaForm.prompt.trim()) {
    ElMessage.warning("人格名称与文案不能为空");
    return;
  }
  savingPersona.value = true;
  try {
    if (personaForm.id) {
      await BotAPI.updatePersona(personaForm.id, {
        name: personaForm.name.trim(),
        prompt: personaForm.prompt.trim(),
      });
    } else {
      await BotAPI.createPersona({
        name: personaForm.name.trim(),
        prompt: personaForm.prompt.trim(),
      });
    }
    personaDialogVisible.value = false;
    await loadPersonas();
  } finally {
    savingPersona.value = false;
  }
}

async function handleActivatePersona(p: QqBotPersona) {
  await BotAPI.activatePersona(p.id);
  await loadPersonas();
}

async function handleDeletePersona(p: QqBotPersona) {
  try {
    await ElMessageBox.confirm(`确定删除人格「${p.name}」吗？`, "删除人格", {
      type: "warning",
      confirmButtonText: "删除",
      cancelButtonText: "取消",
    });
  } catch {
    return;
  }
  await BotAPI.deletePersona(p.id);
  await loadPersonas();
}

function loadAll() {
  return Promise.all([loadStatus(), loadConfig(), loadPersonas()]);
}

onMounted(loadAll);
</script>

<style lang="scss" scoped>
.bot-config-scroll {
  overflow-y: auto;
}

/* 普通卡片（不用 fa-table-card 的 overflow:hidden，避免长表单被裁切无法滚动） */
.bot-config-card {
  flex-shrink: 0;
  margin-top: 12px;
  border-radius: calc(var(--custom-radius) / 2 + 2px) !important;
}

/* ElInputNumber 默认文字居中，这里统一左对齐（与其它表单一致） */
.input-left :deep(.el-input__inner) {
  text-align: left;
}

/* ElInputNumber 在 Element Plus 中默认宽度 150px，表单中需撑满整行（覆盖默认样式） */
.bot-form :deep(.el-input-number) {
  width: 100%;
}

/* 人格列表 */
.persona-section {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 0 4px;
}

.persona-item {
  padding: 12px 16px;
  border: 1px solid var(--el-border-color-light, #e5e7eb);
  border-radius: 8px;

  &--active {
    border-color: var(--el-color-success);
    background: color-mix(in srgb, var(--el-color-success) 6%, transparent);
  }
}

.persona-prompt {
  margin-top: 8px;
  font-size: 12px;
  line-height: 1.6;
  color: var(--el-text-color-secondary);
  white-space: pre-wrap;
  word-break: break-all;
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

/* 底部操作栏固定：滚动内容时始终可见 */
.bot-config-actions {
  position: sticky;
  bottom: 0;
  z-index: 10;
  flex-shrink: 0;
  display: flex;
  gap: 12px;
  padding: 14px 16px;
  margin-top: 12px;
  background: var(--el-bg-color, #fff);
  border: 1px solid var(--el-border-color-light, #e5e7eb);
  border-radius: 8px;
  box-shadow: 0 -2px 8px rgba(0, 0, 0, 0.04);
}
</style>
