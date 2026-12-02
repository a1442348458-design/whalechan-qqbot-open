<template>
  <section v-loading="loading" class="mb-5 max-w-[1100px]">
    <p class="mb-3 text-sm text-gray-500">
      文生图、图片改图、头像重绘和角色卡共用这组 API。请填写支持所需生成方式的模型。
    </p>
    <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
      <div class="flex flex-wrap items-center gap-2">
        <ElSwitch
          v-model="autoFailover"
          aria-label="调用失败时自动切换"
          :disabled="!canUpdate || busy || revision === undefined"
          @change="dirty = true"
        />
        <span class="text-sm">调用失败时按顺序尝试已启用的备用 API</span>
      </div>
      <div>
        <ElButton :disabled="busy" @click="reload">重新加载</ElButton>
        <ElButton
          v-if="canUpdate"
          :disabled="busy || revision === undefined || profiles.length >= 20"
          @click="openEditor()"
        >
          新增 API
        </ElButton>
        <ElButton
          v-if="canUpdate"
          type="primary"
          :loading="saving"
          :disabled="!dirty || loading"
          @click="saveConfig"
        >
          保存图片生成配置
        </ElButton>
      </div>
    </div>

    <ElTable :data="profiles" row-key="id" empty-text="暂无图片生成 API">
      <ElTableColumn label="配置名称" prop="name" min-width="135" show-overflow-tooltip />
      <ElTableColumn label="接口" width="112">
        <template #default="{ row }">{{
          providerNames[row.provider as ImageEditProfile["provider"]]
        }}</template>
      </ElTableColumn>
      <ElTableColumn label="模型 ID" prop="model" min-width="180" show-overflow-tooltip />
      <ElTableColumn label="状态" width="100">
        <template #default="{ row }">
          <ElTag v-if="!row.enabled" type="info" size="small">已停用</ElTag>
          <ElTag v-else-if="row.id === activeId" type="success" size="small">首选</ElTag>
          <ElTag v-else size="small">已启用</ElTag>
        </template>
      </ElTableColumn>
      <ElTableColumn v-if="canUpdate" label="操作" width="244">
        <template #default="{ row, $index }">
          <ElButton link type="primary" :disabled="busy" @click="openEditor(row as DraftProfile)"
            >编辑</ElButton
          >
          <ElButton
            link
            :disabled="busy || !row.enabled || row.id === activeId"
            @click="setActive(row.id)"
            >设为首选</ElButton
          >
          <ElButton link :disabled="busy || $index === 0" @click="move($index, -1)">上移</ElButton>
          <ElButton link :disabled="busy || $index === profiles.length - 1" @click="move($index, 1)"
            >下移</ElButton
          >
          <ElButton link type="danger" :disabled="busy" @click="remove(row as DraftProfile)"
            >删除</ElButton
          >
        </template>
      </ElTableColumn>
    </ElTable>

    <ElDialog
      v-model="editorVisible"
      :title="editingId ? '编辑图片生成 API' : '新增图片生成 API'"
      width="min(570px, 94vw)"
      append-to-body
    >
      <ElForm label-width="100px" @submit.prevent="applyEditor">
        <ElFormItem label="配置名称" required>
          <ElInput v-model="draft.name" maxlength="64" placeholder="例如 Seedream 主线路" />
        </ElFormItem>
        <ElFormItem label="启用"><ElSwitch v-model="draft.enabled" /></ElFormItem>
        <ElFormItem label="API 协议">
          <ElSelect v-model="draft.provider" class="w-full" @change="changeProvider">
            <ElOption
              v-for="(label, value) in providerNames"
              :key="value"
              :label="label"
              :value="value"
            />
          </ElSelect>
        </ElFormItem>
        <ElFormItem label="模型 ID" required>
          <ElInput
            v-model="draft.model"
            maxlength="128"
            :placeholder="defaultModels[draft.provider]"
            :disabled="draft.provider === 'cloudflare'"
          />
        </ElFormItem>
        <ElFormItem v-if="draft.provider === 'cloudflare'" label="账户 ID" required>
          <ElInput
            v-model="accountId"
            maxlength="32"
            placeholder="Workers AI → REST API → 账户 ID"
          />
        </ElFormItem>
        <ElFormItem v-else label="API 根地址">
          <ElInput v-model="draft.base_url" maxlength="255" placeholder="留空使用官方地址" />
        </ElFormItem>
        <ElFormItem label="API Key" :required="draft.enabled && !draft.configured">
          <ElInput
            v-model="draft.api_key"
            type="password"
            autocomplete="new-password"
            maxlength="512"
            :placeholder="draft.configured ? '已设置，留空保留' : '请输入 API Key'"
          />
        </ElFormItem>
        <ElFormItem label="请求超时">
          <ElInputNumber v-model="draft.request_timeout" :min="5" :max="180" :precision="0" />
          <span class="ml-2">秒</span>
        </ElFormItem>
      </ElForm>
      <template #footer>
        <ElButton @click="editorVisible = false">取消</ElButton>
        <ElButton type="primary" @click="applyEditor">应用到列表</ElButton>
      </template>
    </ElDialog>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import BotAPI, { type ImageEditConfig, type ImageEditProfile } from "@/api/module_qqbot/bot";
import { checkPerm } from "@/utils/checkPerm";

type DraftProfile = ImageEditProfile & { api_key: string };
const providerNames: Record<ImageEditProfile["provider"], string> = {
  seedream: "火山方舟",
  gemini: "Gemini",
  openai: "OpenAI 兼容",
  cloudflare: "Cloudflare",
};
const defaultModels: Record<ImageEditProfile["provider"], string> = {
  seedream: "doubao-seedream-5-5-261028",
  gemini: "gemini-3.1-flash-image",
  openai: "gpt-image-1",
  cloudflare: "@cf/black-forest-labs/flux-2-klein-4b",
};
const cloudflareAccountRoot = "https://api.cloudflare.com/client/v4/accounts/";
const newProfile = (): DraftProfile => ({
  id: `image_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 10)}`,
  name: "",
  enabled: true,
  provider: "seedream",
  model: "",
  base_url: "",
  request_timeout: 90,
  configured: false,
  api_key: "",
});

const profiles = ref<DraftProfile[]>([]);
const revision = ref<number>();
const activeId = ref("");
const autoFailover = ref(true);
const loading = ref(false);
const saving = ref(false);
const dirty = ref(false);
const editorVisible = ref(false);
const editingId = ref("");
const draft = ref(newProfile());
const busy = computed(() => loading.value || saving.value);
const canUpdate = computed(() => checkPerm("module_qqbot:bot:update"));
const accountId = computed({
  get: () => draft.value.base_url.replace(cloudflareAccountRoot, ""),
  set: (value) => {
    draft.value.base_url = cloudflareAccountRoot + value.trim();
  },
});

function setConfig(config: ImageEditConfig) {
  profiles.value = config.profiles.map((profile) => ({ ...profile, api_key: "" }));
  revision.value = config.revision;
  activeId.value = config.active_profile_id;
  autoFailover.value = config.auto_failover;
  dirty.value = false;
}

async function reload() {
  if (dirty.value) {
    try {
      await ElMessageBox.confirm("重新加载会丢弃未保存的图片生成配置。", "重新加载配置", {
        type: "warning",
      });
    } catch {
      return;
    }
  }
  loading.value = true;
  try {
    const { data } = await BotAPI.getImageEditConfig();
    setConfig(data.data);
  } finally {
    loading.value = false;
  }
}

function openEditor(profile?: DraftProfile) {
  editingId.value = profile?.id ?? "";
  draft.value = profile ? { ...profile } : newProfile();
  editorVisible.value = true;
}

function changeProvider() {
  draft.value.model = draft.value.provider === "cloudflare" ? defaultModels.cloudflare : "";
  draft.value.base_url = "";
  draft.value.api_key = "";
  draft.value.configured = false;
}

function updateActive() {
  if (!profiles.value.some((profile) => profile.enabled && profile.id === activeId.value)) {
    activeId.value = profiles.value.find((profile) => profile.enabled)?.id ?? "";
  }
  dirty.value = true;
}

function applyEditor() {
  const profile = { ...draft.value };
  profile.name = profile.name.trim();
  profile.model = profile.model.trim();
  profile.base_url = profile.base_url.trim();
  profile.api_key = profile.api_key.trim();
  if (!profile.name || !profile.model) return ElMessage.warning("请填写配置名称和模型 ID");
  if (profile.provider === "cloudflare" && !/^[a-f\d]{32}$/i.test(accountId.value)) {
    return ElMessage.warning("请填写 32 位 Cloudflare 账户 ID");
  }
  if (profile.enabled && !profile.configured && !profile.api_key)
    return ElMessage.warning("请填写 API Key");
  const index = profiles.value.findIndex((item) => item.id === profile.id);
  profiles.value.splice(
    index === -1 ? profiles.value.length : index,
    index === -1 ? 0 : 1,
    profile
  );
  updateActive();
  editorVisible.value = false;
}

function setActive(id: string) {
  activeId.value = id;
  dirty.value = true;
}

function move(index: number, delta: number) {
  const target = profiles.value[index + delta];
  const current = profiles.value[index];
  if (!target || !current) return;
  [profiles.value[index], profiles.value[index + delta]] = [target, current];
  dirty.value = true;
}

async function remove(profile: DraftProfile) {
  try {
    await ElMessageBox.confirm(`删除「${profile.name}」？保存后生效。`, "删除图片生成 API", {
      type: "warning",
    });
  } catch {
    return;
  }
  profiles.value = profiles.value.filter((item) => item.id !== profile.id);
  updateActive();
}

async function saveConfig() {
  if (revision.value === undefined) return;
  saving.value = true;
  try {
    const { data } = await BotAPI.saveImageEditConfig({
      revision: revision.value,
      active_profile_id: activeId.value,
      auto_failover: autoFailover.value,
      profiles: profiles.value.map((profile) => ({
        id: profile.id,
        name: profile.name,
        enabled: profile.enabled,
        provider: profile.provider,
        model: profile.model,
        base_url: profile.base_url,
        request_timeout: profile.request_timeout,
        api_key: profile.api_key,
      })),
    });
    setConfig(data.data);
  } finally {
    saving.value = false;
  }
}

onMounted(reload);
</script>
