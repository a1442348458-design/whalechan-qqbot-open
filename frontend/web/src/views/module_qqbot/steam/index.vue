<template>
  <div class="fa-full-height steam-page">
    <ElCard class="fa-table-card">
      <FaTableHeader v-model:columns="columnChecks" :loading="loading" @refresh="loadGroups">
        <template #left>
          <div class="toolbar">
            <ElButton v-hasPerm="PERM" type="primary" @click="openPushDialog">立即推送</ElButton>
            <ElButton @click="openSchedule">推送时间设置</ElButton>
            <ElButton
              v-hasPerm="PERM"
              :disabled="bulkDisabled"
              :loading="bulk?.kind === undefined && bulk?.enabled === true"
              @click="setAllSubscriptions(true)"
              >全部开启</ElButton
            >
            <ElButton
              v-hasPerm="PERM"
              :disabled="bulkDisabled"
              :loading="bulk?.kind === undefined && bulk?.enabled === false"
              @click="setAllSubscriptions(false)"
              >全部关闭</ElButton
            >
          </div>
        </template>
      </FaTableHeader>
      <p class="steam-hint table-summary">
        {{ scheduleSummary }}。全部开关应用于所有群的三类推送。
      </p>
      <FaTable row-key="value" :data="pushRows" :columns="columns" :loading="loading">
        <template #label="{ row }">
          <div class="group-name">{{ row.label }}</div>
        </template>
        <template #enabledCount="{ row }">
          <ElTag :type="row.enabledCount ? 'success' : 'info'" size="small" effect="plain">
            {{ row.enabledCount }} 群
          </ElTag>
        </template>
        <template #disabledCount="{ row }">{{ row.disabledCount }} 群</template>
        <template #operation="{ row }">
          <ElButton
            link
            type="primary"
            :aria-label="'查看 ' + row.label + ' 详情'"
            @click="openDetails(row)"
          >
            详情
          </ElButton>
        </template>
      </FaTable>
    </ElCard>

    <ElDialog
      v-model="detailVisible"
      :title="detailKind ? detailKind.label + ' · 群订阅详情' : '群订阅详情'"
      width="min(720px, calc(100vw - 24px))"
      top="5vh"
      destroy-on-close
      :close-on-click-modal="!bulk"
      :close-on-press-escape="!bulk"
      :show-close="!bulk"
    >
      <div v-if="detailKind">
        <div class="detail-tools">
          <ElInput v-model="keyword" clearable placeholder="搜索群名或群号" aria-label="搜索群" />
          <div class="toolbar">
            <ElButton
              v-hasPerm="PERM"
              :disabled="bulkDisabled"
              :loading="bulk?.kind === detailKind.value && bulk?.enabled === true"
              @click="setAllSubscriptions(true, detailKind.value)"
              >全部开启</ElButton
            >
            <ElButton
              v-hasPerm="PERM"
              :disabled="bulkDisabled"
              :loading="bulk?.kind === detailKind.value && bulk?.enabled === false"
              @click="setAllSubscriptions(false, detailKind.value)"
              >全部关闭</ElButton
            >
          </div>
        </div>
        <p class="steam-hint table-summary">
          这里的批量开关只控制 {{ detailKind.label }}，范围包括全部群聊。
        </p>
        <FaTable
          row-key="group_id"
          :data="filteredGroups"
          :columns="groupColumns"
          :loading="loading"
          :max-height="420"
          :empty-text="groups.length ? '没有匹配的群' : '暂无群聊，请确认机器人已连接并加入群聊'"
        >
          <template #group_name="{ row }">
            <div class="group-name">{{ row.group_name || "未命名群聊" }}</div>
          </template>
          <template #status="{ row }">
            <div v-if="detailKind" class="subscription-state">
              <ElSwitch
                v-hasPerm="PERM"
                :model-value="row.subscriptions[detailKind.value]"
                :aria-label="groupLabel(row) + ' ' + detailKind.label"
                :loading="!!pending[switchKey(row.group_id, detailKind.value)]"
                :disabled="!!bulk || loading"
                @change="(value) => setDetailSubscription(row, value === true)"
              />
              <span>{{ row.subscriptions[detailKind.value] ? "已开启" : "已关闭" }}</span>
            </div>
          </template>
        </FaTable>
      </div>
      <template #footer>
        <ElButton :disabled="!!bulk" @click="detailVisible = false">关闭</ElButton>
      </template>
    </ElDialog>

    <ElDialog
      v-model="pushVisible"
      title="立即推送"
      width="min(640px, calc(100vw - 24px))"
      top="5vh"
      :close-on-click-modal="false"
      :close-on-press-escape="!pushing"
      :show-close="!pushing"
    >
      <div class="field-label">推送类型</div>
      <ElCheckboxGroup v-model="pushKinds" :disabled="pushing" aria-label="推送类型">
        <ElCheckbox v-for="item in kinds" :key="item.value" :value="item.value">
          {{ item.label }}
        </ElCheckbox>
      </ElCheckboxGroup>

      <div class="recipient-heading">
        <span class="field-label">接收群</span>
        <span class="steam-hint">已选 {{ selectedGroups.length }} 群</span>
      </div>
      <ElInput
        v-model="recipientKeyword"
        clearable
        placeholder="按群名或群号搜索"
        aria-label="搜索接收群"
        :disabled="pushing"
      />
      <ElCheckboxGroup
        v-model="selectedGroups"
        class="recipient-list"
        aria-label="接收群"
        :disabled="loading || pushing"
      >
        <ElCheckbox v-for="group in recipients" :key="group.group_id" :value="group.group_id">
          {{ groupLabel(group) }}
        </ElCheckbox>
        <span v-if="!recipients.length" class="steam-hint">
          {{ loading ? "正在加载群聊…" : "没有匹配的群" }}
        </span>
      </ElCheckboxGroup>
      <p class="steam-hint">本次发送不会修改订阅。史低只发送到已开启的群。</p>
      <ElAlert
        v-if="pushFeedback"
        class="mt-3"
        :title="pushFeedback.text"
        :type="pushFeedback.type"
        :closable="false"
        show-icon
      />
      <template #footer>
        <ElButton :disabled="pushing" @click="pushVisible = false">关闭</ElButton>
        <ElButton
          v-hasPerm="PERM"
          type="primary"
          :loading="pushing"
          :disabled="loading || !pushKinds.length || !selectedGroups.length"
          @click="pushNow"
        >
          发送到所选群{{ selectedGroups.length ? "（" + selectedGroups.length + "）" : "" }}
        </ElButton>
      </template>
    </ElDialog>

    <ElDialog
      v-model="scheduleVisible"
      title="推送时间设置"
      width="min(560px, calc(100vw - 24px))"
      :close-on-click-modal="!savingSchedule"
      :close-on-press-escape="!savingSchedule"
      :show-close="!savingSchedule"
    >
      <ElAlert
        title="按间隔检查，发现新内容才自动推送。没有固定的每周推送日。"
        type="info"
        :closable="false"
        show-icon
      />
      <p v-if="scheduleLoading" class="steam-hint">正在读取推送时间…</p>
      <p v-else-if="!scheduleDraft" class="steam-hint">
        推送时间暂时无法读取，请重新打开设置重试。
      </p>
      <ElForm v-else label-position="top" class="schedule-form" :disabled="savingSchedule">
        <ElFormItem label="自动检查间隔（分钟）">
          <ElInputNumber
            v-model="scheduleDraft.interval_minutes"
            :min="10"
            :max="1440"
            :precision="0"
            aria-label="自动检查间隔"
          />
          <p class="steam-hint">
            原默认值
            {{ scheduleSettings?.defaults.interval_minutes }} 分钟。新间隔从下一轮计时起生效。
          </p>
        </ElFormItem>
        <ElFormItem label="免打扰时段（北京时间，整点）">
          <div class="quiet-hours">
            <ElInputNumber
              v-model="scheduleDraft.quiet_start"
              :min="0"
              :max="23"
              :precision="0"
              aria-label="免打扰开始"
            />
            <span>至</span>
            <ElInputNumber
              v-model="scheduleDraft.quiet_end"
              :min="0"
              :max="23"
              :precision="0"
              aria-label="免打扰结束"
            />
          </div>
          <p class="steam-hint">
            原默认
            {{
              formatQuietHours(scheduleSettings?.defaults)
            }}。起止相同表示关闭免打扰，手动推送可在免打扰时段发送。
          </p>
        </ElFormItem>
      </ElForm>
      <template #footer>
        <ElButton
          v-hasPerm="PERM"
          :disabled="scheduleLoading || savingSchedule || !scheduleSettings"
          @click="restoreScheduleDefaults"
          >填入默认值</ElButton
        >
        <ElButton
          v-hasPerm="PERM"
          type="primary"
          :loading="savingSchedule"
          :disabled="scheduleLoading || !validSchedule"
          @click="saveSchedule"
          >保存</ElButton
        >
      </template>
    </ElDialog>
  </div>
</template>

<script setup lang="ts">
import {
  SteamAPI,
  type SteamGroup,
  type SteamPushKind,
  type SteamSchedule,
  type SteamScheduleSettings,
} from "@/api/module_qqbot/steam";
import type { ColumnOption } from "@/types/component";

defineOptions({ name: "QqBotSteam", inheritAttrs: false });

const PERM = "module_qqbot:bot:update";
type PushItem = { value: SteamPushKind; label: string };
const kinds: PushItem[] = [
  { value: "giveaway", label: "Steam 喜加一" },
  { value: "epic_giveaway", label: "Epic 喜加一" },
  { value: "group_lows", label: "小黑盒史低" },
];

const groups = ref<SteamGroup[]>([]);
const keyword = ref("");
const recipientKeyword = ref("");
const loading = ref(false);
const pushing = ref(false);
const pushVisible = ref(false);
const bulk = ref<{ enabled: boolean; kind?: SteamPushKind }>();
const detailVisible = ref(false);
const detailKind = ref<PushItem>();
const scheduleVisible = ref(false);
const scheduleLoading = ref(false);
const savingSchedule = ref(false);
const scheduleSettings = ref<SteamScheduleSettings>();
const scheduleDraft = ref<SteamSchedule>();
const validSchedule = computed(() => {
  const draft = scheduleDraft.value;
  return (
    draft &&
    Number.isInteger(draft.interval_minutes) &&
    draft.interval_minutes >= 10 &&
    draft.interval_minutes <= 1440 &&
    [draft.quiet_start, draft.quiet_end].every(
      (hour) => Number.isInteger(hour) && hour >= 0 && hour <= 23
    )
  );
});
const scheduleSummary = computed(() => {
  const current = scheduleSettings.value?.current;
  return current
    ? "每 " +
        current.interval_minutes +
        " 分钟检查，有新内容才推送 · 免打扰 " +
        formatQuietHours(current)
    : "按间隔检查，有新内容才推送";
});
const pushKinds = ref<SteamPushKind[]>([]);
const selectedGroups = ref<number[]>([]);
const pending = reactive<Record<string, boolean>>({});
const pushFeedback = ref<{ text: string; type: "success" | "warning" | "info" }>();
const hasPending = computed(() => Object.keys(pending).length > 0);

const bulkDisabled = computed(
  () => loading.value || hasPending.value || !!bulk.value || !groups.value.length
);
const filteredGroups = computed(() => matchingGroups(keyword.value));
const recipients = computed(() => matchingGroups(recipientKeyword.value));
const pushRows = computed(() =>
  kinds.map((item) => {
    const enabledCount = groups.value.filter((group) => group.subscriptions[item.value]).length;
    return { ...item, enabledCount, disabledCount: groups.value.length - enabledCount };
  })
);
const { columns, columnChecks } = useTableColumns((): ColumnOption[] => [
  { prop: "label", label: "推送项目", minWidth: 160, useSlot: true },
  { prop: "enabledCount", label: "已开启", minWidth: 100, useSlot: true },
  { prop: "disabledCount", label: "已关闭", minWidth: 100, useSlot: true },
  { prop: "operation", label: "操作", width: 100, fixed: "right", useSlot: true },
]);
const groupColumns: ColumnOption<SteamGroup>[] = [
  { prop: "group_name", label: "群聊", minWidth: 140, useSlot: true, showOverflowTooltip: true },
  { prop: "group_id", label: "群号", minWidth: 120 },
  { prop: "status", label: "自动推送", width: 130, useSlot: true },
];

function groupLabel(group: SteamGroup) {
  return group.group_name
    ? group.group_name + "（" + group.group_id + "）"
    : String(group.group_id);
}

function matchingGroups(keyword: string) {
  const term = keyword.trim().toLowerCase();
  return groups.value.filter((group) => groupLabel(group).toLowerCase().includes(term));
}

function switchKey(groupId: number, kind: SteamPushKind) {
  return groupId + ":" + kind;
}

async function loadGroups() {
  if (loading.value || hasPending.value || bulk.value !== undefined) return;
  loading.value = true;
  try {
    updateGroups((await SteamAPI.groupSubscriptions()).data.data);
  } finally {
    loading.value = false;
  }
}

async function setSubscription(group: SteamGroup, kind: SteamPushKind, enabled: boolean) {
  const key = switchKey(group.group_id, kind);
  if (
    loading.value ||
    bulk.value !== undefined ||
    pending[key] ||
    group.subscriptions[kind] === enabled
  )
    return;
  pending[key] = true;
  try {
    await SteamAPI.setGroupSubscription(group.group_id, kind, enabled);
    group.subscriptions[kind] = enabled;
  } finally {
    delete pending[key];
  }
}

function updateGroups(rows: SteamGroup[]) {
  groups.value = rows;
  const currentIds = new Set(rows.map((group) => group.group_id));
  selectedGroups.value = selectedGroups.value.filter((groupId) => currentIds.has(groupId));
}

function openDetails(item: PushItem) {
  detailKind.value = item;
  keyword.value = "";
  detailVisible.value = true;
}

async function setDetailSubscription(group: SteamGroup, enabled: boolean) {
  if (detailKind.value) await setSubscription(group, detailKind.value.value, enabled);
}

async function setAllSubscriptions(enabled: boolean, kind?: SteamPushKind) {
  if (bulkDisabled.value) return;
  bulk.value = { enabled, kind };
  try {
    updateGroups((await SteamAPI.setAllGroupSubscriptions(enabled, kind)).data.data);
  } finally {
    bulk.value = undefined;
  }
}

function openPushDialog() {
  pushKinds.value = [];
  selectedGroups.value = [];
  recipientKeyword.value = "";
  pushFeedback.value = undefined;
  pushVisible.value = true;
}

function formatQuietHours(schedule?: SteamSchedule) {
  if (!schedule) return "";
  if (schedule.quiet_start === schedule.quiet_end) return "关闭";
  const hour = (value: number) => String(value).padStart(2, "0") + ":00";
  return hour(schedule.quiet_start) + "–" + hour(schedule.quiet_end);
}

async function loadSchedule() {
  if (scheduleLoading.value) return;
  scheduleLoading.value = true;
  try {
    scheduleSettings.value = (await SteamAPI.schedule()).data.data;
    scheduleDraft.value = { ...scheduleSettings.value.current };
  } finally {
    scheduleLoading.value = false;
  }
}

async function openSchedule() {
  scheduleVisible.value = true;
  await loadSchedule();
}

function restoreScheduleDefaults() {
  if (scheduleSettings.value) scheduleDraft.value = { ...scheduleSettings.value.defaults };
}

async function saveSchedule() {
  if (
    !scheduleSettings.value ||
    !scheduleDraft.value ||
    !validSchedule.value ||
    savingSchedule.value
  )
    return;
  savingSchedule.value = true;
  const values = { ...scheduleDraft.value };
  try {
    await SteamAPI.saveSchedule(values);
    scheduleSettings.value.current = values;
    scheduleVisible.value = false;
  } finally {
    savingSchedule.value = false;
  }
}

async function pushNow() {
  if (loading.value || pushing.value || !pushKinds.value.length || !selectedGroups.value.length)
    return;
  pushing.value = true;
  pushFeedback.value = undefined;
  try {
    const {
      sent = 0,
      failed = 0,
      skipped,
    } = (await SteamAPI.pushNow(pushKinds.value, selectedGroups.value)).data.data;
    if (skipped) {
      pushFeedback.value = { text: skipped, type: "warning" };
    } else if (sent || failed) {
      pushFeedback.value = {
        text: "推送完成 " + sent + " 组，失败 " + failed + " 组",
        type: failed ? "warning" : "success",
      };
    } else {
      pushFeedback.value = {
        text: "当前没有可推送的活动，或所选群尚未开启史低推送。",
        type: "info",
      };
    }
  } finally {
    pushing.value = false;
  }
}

onMounted(() => {
  void loadGroups();
  void loadSchedule();
});
</script>

<style scoped>
.steam-page {
  overflow-y: auto;
}

.steam-hint {
  margin: 4px 0 0;
  font-size: 13px;
  color: var(--el-text-color-secondary);
}

.field-label {
  display: block;
  margin-bottom: 6px;
  font-size: 13px;
  font-weight: 600;
}

.toolbar,
.detail-tools,
.subscription-state,
.recipient-heading,
.quiet-hours {
  display: flex;
  align-items: center;
  gap: 10px;
}

.toolbar {
  flex-wrap: wrap;
}

.recipient-heading {
  justify-content: space-between;
  margin-top: 12px;
}

.recipient-list {
  display: flex;
  flex-direction: column;
  height: clamp(180px, 34vh, 340px);
  padding: 6px 12px;
  margin: 8px 0;
  overflow-y: auto;
  border: 1px solid var(--el-border-color);
  border-radius: 6px;
}

.recipient-list :deep(.el-checkbox) {
  flex-shrink: 0;
  max-width: 100%;
  margin-right: 0;
}

.recipient-list :deep(.el-checkbox__label) {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.schedule-form {
  margin-top: 14px;
}

.schedule-form .steam-hint {
  width: 100%;
}

.quiet-hours {
  flex-wrap: wrap;
}

.detail-tools {
  flex-wrap: wrap;
  justify-content: space-between;
}

.detail-tools .el-input {
  flex: 0 1 280px;
}

.table-summary {
  margin: 10px 0;
}

.subscription-state {
  white-space: nowrap;
}

.group-name {
  font-weight: 500;
}
</style>
