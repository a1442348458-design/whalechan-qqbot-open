<template>
  <div class="fa-full-height petpet-editor">
    <div class="editor-heading">
      <div>
        <h2>Petpet 制作</h2>
        <span v-if="frames.length" class="editor-summary"
          >{{ frames.length }} 帧 · {{ width }} × {{ height }} ·
          {{ (1000 / delay).toFixed(1) }} FPS</span
        >
      </div>
      <ElButton
        v-hasPerm="'module_qqbot:bot:update'"
        type="primary"
        :disabled="!frames.length || busy"
        @click="save"
        >保存为新模板</ElButton
      >
    </div>
    <div class="editor-grid" v-loading="busy">
      <ElCard class="editor-panel settings-panel" shadow="never">
        <template #header>素材与参数</template>
        <ElForm label-position="top">
          <ElFormItem label="上传素材"
            ><div class="upload-control">
              <ElButton type="primary" :disabled="busy" @click="sourceInput?.click()"
                >选择素材图片 / GIF</ElButton
              ><span class="upload-filename">{{ sourceName || "尚未选择素材" }}</span>
            </div>
            <input
              ref="sourceInput"
              hidden
              type="file"
              accept="image/gif,image/png,image/jpeg,image/webp"
              :disabled="busy"
              @change="upload"
          /></ElFormItem>
          <ElFormItem label="模板标识" required
            ><ElInput
              v-model="key"
              maxlength="64"
              placeholder="如 my_pet（小写字母开头，字母/数字/下划线）"
          /></ElFormItem>
          <ElFormItem label="触发词（逗号分隔）"
            ><ElInput v-model="aliases" placeholder="例如：拍拍,安慰"
          /></ElFormItem>
          <ElFormItem label="每帧时长 / 毫秒"
            ><ElInputNumber v-model="delay" :min="20" :max="2000" :step="10" /><span class="hint"
              >约 {{ (1000 / delay).toFixed(1) }} FPS</span
            ></ElFormItem
          >
          <ElDivider>当前头像位置 {{ selected + 1 }}</ElDivider
          ><ElFormItem label="使用谁的头像"
            ><ElRadioGroup v-model="slot.role"
              ><ElRadioButton value="FROM">发起者</ElRadioButton
              ><ElRadioButton value="TO">被 @ 者</ElRadioButton></ElRadioGroup
            ></ElFormItem
          ><ElFormItem label="头像填充"
            ><ElSelect v-model="fit"
              ><ElOption label="裁剪填满" value="COVER" /><ElOption
                label="完整包含"
                value="CONTAIN" /><ElOption label="拉伸填满" value="FILL" /></ElSelect
          ></ElFormItem>
          <ElFormItem label="旋转角度（顺时针）"
            ><ElInputNumber v-model="angle" :min="-180" :max="180"
          /></ElFormItem>
          <ElFormItem label="头像区域形状"
            ><ElRadioGroup v-model="round"
              ><ElRadioButton :value="false">矩形</ElRadioButton
              ><ElRadioButton :value="true">圆形</ElRadioButton></ElRadioGroup
            ></ElFormItem
          >
          <ElFormItem label="头像在素材上层"
            ><ElSwitch v-model="onTop" />
            <p class="hint">下层模式需要素材本身有透明区域。</p></ElFormItem
          >
          <ElFormItem label="加入随机表情"><ElSwitch v-model="inRandom" /></ElFormItem>
        </ElForm>
      </ElCard>
      <ElCard class="editor-panel canvas-panel" shadow="never">
        <template #header
          ><div class="toolbar">
            <span>逐帧编辑 {{ width }} × {{ height }}</span
            ><ElTag v-if="frames.length">{{ current + 1 }} / {{ frames.length }} 帧</ElTag>
          </div></template
        >
        <p class="hint canvas-hint">
          拖动空白处绘制{{ round ? "圆形" : "矩形" }}，按住已有区域移动，拖动选中区域四角调整大小。
        </p>
        <div v-if="active" class="slot-toolbar">
          <ElButton
            v-for="(item, i) in slots"
            :key="i"
            :type="selected === i ? 'primary' : 'default'"
            :plain="selected !== i"
            @click="selected = i"
            >位置 {{ i + 1 }} · {{ item.role === "FROM" ? "发起者" : "被 @ 者" }}</ElButton
          >
          <ElButton :disabled="slots.length >= 8" @click="addSlot">新增头像位置</ElButton>
          <ElButton type="danger" plain :disabled="slots.length <= 1" @click="removeSlot"
            >删除选中位置</ElButton
          >
        </div>
        <div v-if="active" class="drawing-stage">
          <svg
            :width="width"
            :height="height"
            :viewBox="`0 0 ${width} ${height}`"
            role="img"
            aria-label="拖动框选当前帧头像区域"
            @pointerdown="startDraw"
            @pointermove="moveDraw"
            @pointerup="endDraw"
            @pointercancel="endDraw"
            @lostpointercapture="endDraw"
          >
            <image :href="active.image" :width="width" :height="height" />
            <g v-for="(item, i) in slots" :key="i">
              <component
                :is="item.round ? 'circle' : 'rect'"
                class="avatar-region"
                :data-slot="i"
                v-bind="
                  item.round
                    ? {
                        cx: boxAt(i)[0] + boxAt(i)[2] / 2,
                        cy: boxAt(i)[1] + boxAt(i)[3] / 2,
                        r: boxAt(i)[2] / 2,
                      }
                    : { x: boxAt(i)[0], y: boxAt(i)[1], width: boxAt(i)[2], height: boxAt(i)[3] }
                "
                :fill="item.role === 'FROM' ? '#e6a23c44' : '#409eff44'"
                :stroke="item.role === 'FROM' ? '#e6a23c' : '#409eff'"
                :stroke-width="Math.max(1, width / 250) * (selected === i ? 2 : 1)"
                :stroke-dasharray="selected === i ? undefined : '4 3'"
              />
              <text
                v-if="boxAt(i)[2] && boxAt(i)[3]"
                :x="boxAt(i)[0] + 2"
                :y="boxAt(i)[1] + Math.max(10, width / 40)"
                :font-size="Math.max(10, width / 40)"
                :fill="item.role === 'FROM' ? '#b36b00' : '#005bbb'"
                style="pointer-events: none"
              >
                {{ i + 1 }} · {{ item.role === "FROM" ? "发起者" : "被 @ 者" }}
              </text>
              <template v-if="selected === i && boxAt(i)[2] && boxAt(i)[3]">
                <rect
                  v-for="corner in ['nw', 'ne', 'sw', 'se']"
                  :key="corner"
                  class="resize-handle"
                  :data-slot="i"
                  :data-corner="corner"
                  :x="
                    boxAt(i)[0] +
                    (corner.includes('e') ? boxAt(i)[2] : 0) -
                    Math.max(6, width / 80) / 2
                  "
                  :y="
                    boxAt(i)[1] +
                    (corner.includes('s') ? boxAt(i)[3] : 0) -
                    Math.max(6, width / 80) / 2
                  "
                  :width="Math.max(6, width / 80)"
                  :height="Math.max(6, width / 80)"
                  fill="white"
                  stroke="#409eff"
                  vector-effect="non-scaling-stroke"
                  :style="{ cursor: `${corner}-resize` }"
                />
              </template>
            </g>
          </svg>
        </div>
        <ElEmpty v-else description="先上传一张动图或静态图片" />
        <template v-if="active">
          <div class="box-fields">
            <label v-for="(label, i) in ['X', 'Y', '宽', '高']" :key="label"
              >{{ label
              }}<ElInputNumber
                :model-value="active.box[i]"
                :min="0"
                :max="i % 2 === 0 ? width : height"
                controls-position="right"
                @update:model-value="setBox(i, $event)"
            /></label>
          </div>
          <div class="toolbar actions">
            <ElButton :disabled="current === 0" @click="current--">上一帧</ElButton
            ><ElButton :disabled="current === frames.length - 1" @click="current++">下一帧</ElButton
            ><ElButton @click="copyPrevious" :disabled="current === 0">沿用上一帧</ElButton
            ><ElButton @click="applyAll">当前帧全部位置应用到所有帧</ElButton
            ><ElButton @click="active.box = [0, 0, 0, 0]">隐藏本帧选中位置</ElButton>
          </div>
          <div class="filmstrip">
            <button
              v-for="(frame, i) in frames"
              :key="i"
              :class="{ selected: i === current }"
              :aria-label="`编辑第 ${i + 1} 帧`"
              @click="current = i"
            >
              <img :src="frame.image" alt="" /><span
                >{{ i + 1 }}
                {{ frame.boxes?.[selected]?.[2] && frame.boxes?.[selected]?.[3] ? "✓" : "—" }}</span
              >
            </button>
          </div>
        </template>
      </ElCard>
      <ElCard class="editor-panel preview-panel" shadow="never">
        <template #header>实际合成预览</template>
        <ElForm label-position="top" class="preview-avatar-form">
          <ElFormItem label="发起者测试头像（可选）"
            ><div class="upload-control">
              <ElButton type="warning" plain :disabled="busy" @click="fromAvatarInput?.click()"
                >选择发起者头像</ElButton
              ><span class="upload-filename">{{ fromAvatarName || "默认发起者头像" }}</span>
            </div>
            <input
              ref="fromAvatarInput"
              hidden
              type="file"
              accept="image/png,image/jpeg,image/webp,image/gif"
              @change="uploadAvatar($event, 'FROM')"
            /><ElButton
              v-if="fromAvatar"
              link
              @click="
                fromAvatar = undefined;
                fromAvatarName = '';
              "
              >恢复默认</ElButton
            ></ElFormItem
          >
          <ElFormItem label="被 @ 者测试头像（可选）"
            ><div class="upload-control">
              <ElButton type="primary" plain :disabled="busy" @click="avatarInput?.click()"
                >选择测试头像</ElButton
              ><span class="upload-filename">{{ avatarName || "使用默认头像" }}</span>
            </div>
            <input
              ref="avatarInput"
              hidden
              type="file"
              accept="image/png,image/jpeg,image/webp,image/gif"
              @change="uploadAvatar($event, 'TO')"
          /></ElFormItem>
        </ElForm>
        <ElButton :disabled="!frames.length || busy" type="primary" @click="preview"
          >生成动态 / 静态预览</ElButton
        >
        <ElButton
          v-if="avatar"
          @click="
            avatar = undefined;
            avatarName = '';
          "
          >默认头像</ElButton
        >
        <template v-if="result"
          ><div class="preview-stage">
            <img class="preview-image" :src="result.data_url" alt="Petpet 合成预览" />
          </div>
          <a :href="result.data_url" :download="result.filename">下载预览图片</a></template
        >
        <ElEmpty v-else description="框选区域后生成预览" />
      </ElCard>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch, onMounted, onBeforeUnmount } from "vue";
import { onBeforeRouteLeave } from "vue-router";
import { ElMessage, ElMessageBox } from "element-plus";
import {
  PetpetAPI,
  type PetpetDraft,
  type PetpetEditorFrame,
  type PetpetEditorSlot,
  type PetpetResult,
} from "@/api/module_qqbot/petpet";

defineOptions({ name: "QqBotPetpetEditor" });
type Box = PetpetEditorFrame["box"];
const frames = ref<(PetpetEditorFrame & { boxes: Box[] })[]>([]);
const selected = ref(0);
function newSlot(role: "FROM" | "TO" = "TO"): PetpetEditorSlot {
  return { role, round: true, on_top: true, fit: "COVER", angle: 0 };
}
const slots = ref<PetpetEditorSlot[]>([newSlot()]);
const slot = computed(() => slots.value[selected.value]!);
const fit = computed({
  get: () => slot.value.fit,
  set: (value) => {
    slot.value.fit = value;
  },
});
const angle = computed({
  get: () => slot.value.angle,
  set: (value) => {
    slot.value.angle = value;
  },
});
const round = computed({
  get: () => slot.value.round,
  set: (value) => {
    slot.value.round = value;
    if (value)
      frames.value.forEach((frame) => {
        const box = frame.boxes[selected.value]!;
        box[2] = box[3] = Math.min(box[2], box[3]);
      });
  },
});
const onTop = computed({
  get: () => slot.value.on_top,
  set: (value) => {
    slot.value.on_top = value;
  },
});
const fromAvatarInput = ref<HTMLInputElement>();
const fromAvatar = ref<string>();
const fromAvatarName = ref("");
const sourceInput = ref<HTMLInputElement>();
const avatarInput = ref<HTMLInputElement>();
const sourceName = ref(""),
  avatarName = ref("");
const width = ref(0),
  height = ref(0),
  current = ref(0),
  busy = ref(false);
const key = ref("my_pet"),
  aliases = ref(""),
  delay = ref(65);
const inRandom = ref(false),
  avatar = ref<string>();
const result = ref<PetpetResult>();
const active = computed(() => {
  const frame = frames.value[current.value];
  if (!frame) return undefined;
  return {
    image: frame.image,
    get box(): Box {
      return frame.boxes[selected.value]!;
    },
    set box(value: Box) {
      frame.boxes[selected.value] = value;
    },
  };
});
function boxAt(index: number): Box {
  return frames.value[current.value]?.boxes[index] || [0, 0, 0, 0];
}
function addSlot() {
  if (slots.value.length >= 8) {
    ElMessage.warning("最多支持 8 个头像位置");
    return false;
  }
  slots.value.push(newSlot(slots.value.some((s) => s.role === "TO") ? "FROM" : "TO"));
  frames.value.forEach((frame) => frame.boxes.push([0, 0, 0, 0]));
  selected.value = slots.value.length - 1;
  return true;
}
function removeSlot() {
  if (slots.value.length <= 1) return;
  const index = selected.value;
  selected.value = 0;
  slots.value.splice(index, 1);
  frames.value.forEach((frame) => frame.boxes.splice(index, 1));
}
let origin: [number, number] | undefined;
let movingBox: PetpetEditorFrame["box"] | undefined;
let resizeCorner: string | undefined;

function draft(): PetpetDraft {
  return {
    key: key.value.trim(),
    aliases: aliases.value
      .split(/[,，]/)
      .map((s) => s.trim())
      .filter(Boolean),
    frames: frames.value.map((frame) => ({ ...frame, box: frame.boxes[0]! })),
    slots: slots.value,
    from_avatar: fromAvatar.value,
    delay: delay.value,
    fit: fit.value,
    angle: angle.value,
    round: round.value,
    on_top: onTop.value,
    in_random: inRandom.value,
    avatar: avatar.value,
  };
}
function valid() {
  if (!/^[a-z][a-z0-9_]{0,63}$/.test(key.value.trim())) {
    ElMessage.warning("模板标识需以小写字母开头，只包含小写字母、数字和下划线");
    return false;
  }
  return frames.value.length > 0;
}
async function upload(event: Event) {
  const input = event.target as HTMLInputElement,
    file = input.files?.[0];
  input.value = "";
  if (!file) return;
  if (file.size > 15 * 1024 * 1024) {
    ElMessage.warning("素材不能超过 15 MB");
    return;
  }
  if (frames.value.length) {
    try {
      await ElMessageBox.confirm("重新上传将替换当前未保存的帧和区域，继续吗？", "替换素材");
    } catch {
      return;
    }
  }
  busy.value = true;
  try {
    const form = new FormData();
    form.append("file", file);
    const { data } = await PetpetAPI.split(form);
    slots.value = [newSlot()];
    selected.value = 0;
    frames.value = data.data.frames.map((frame) => ({ ...frame, boxes: [[...frame.box]] }));
    sourceName.value = file.name;
    width.value = data.data.width;
    height.value = data.data.height;
    delay.value = data.data.delay;
    current.value = 0;
    result.value = undefined;
  } finally {
    busy.value = false;
  }
}
function point(event: PointerEvent): [number, number] {
  const rect = (event.currentTarget as SVGSVGElement).getBoundingClientRect();
  return [
    Math.round(
      Math.max(0, Math.min(width.value, ((event.clientX - rect.left) / rect.width) * width.value))
    ),
    Math.round(
      Math.max(0, Math.min(height.value, ((event.clientY - rect.top) / rect.height) * height.value))
    ),
  ];
}
function startDraw(event: PointerEvent) {
  if (event.button !== 0 || origin || !active.value) return;
  const target = event.target as Element;
  resizeCorner = target.getAttribute("data-corner") || undefined;
  const hit = target.classList.contains("avatar-region") || !!resizeCorner;
  if (hit) selected.value = Number(target.getAttribute("data-slot"));
  else if (active.value.box[2] && active.value.box[3] && !addSlot()) return;
  origin = point(event);
  movingBox = hit ? [...active.value!.box] : undefined;
  (event.currentTarget as SVGSVGElement).setPointerCapture(event.pointerId);
  moveDraw(event);
}
function moveDraw(event: PointerEvent) {
  if (!origin || !active.value) return;
  const [x, y] = point(event);
  if (movingBox) {
    const [left, top, w, h] = movingBox;
    if (resizeCorner) {
      const west = resizeCorner.includes("w");
      const north = resizeCorner.includes("n");
      const anchorX = west ? left + w : left;
      const anchorY = north ? top + h : top;
      let nextW = Math.max(1, west ? anchorX - x : x - anchorX);
      let nextH = Math.max(1, north ? anchorY - y : y - anchorY);
      if (round.value) {
        nextW = nextH = Math.min(
          Math.max(nextW, nextH),
          west ? anchorX : width.value - anchorX,
          north ? anchorY : height.value - anchorY
        );
      }
      active.value.box = [
        west ? anchorX - nextW : anchorX,
        north ? anchorY - nextH : anchorY,
        nextW,
        nextH,
      ];
      return;
    }
    active.value.box = [
      Math.max(0, Math.min(width.value - w, left + x - origin[0])),
      Math.max(0, Math.min(height.value - h, top + y - origin[1])),
      w,
      h,
    ];
    return;
  }
  if (round.value) {
    const side = Math.min(
      Math.max(Math.abs(x - origin[0]), Math.abs(y - origin[1])),
      x < origin[0] ? origin[0] : width.value - origin[0],
      y < origin[1] ? origin[1] : height.value - origin[1]
    );
    active.value.box = [
      x < origin[0] ? origin[0] - side : origin[0],
      y < origin[1] ? origin[1] - side : origin[1],
      side,
      side,
    ];
    return;
  }
  active.value.box = [
    Math.min(x, origin[0]),
    Math.min(y, origin[1]),
    Math.abs(x - origin[0]),
    Math.abs(y - origin[1]),
  ];
}
function endDraw() {
  origin = undefined;
  movingBox = undefined;
  resizeCorner = undefined;
}
function setBox(index: number, value: number | undefined) {
  if (!active.value) return;
  active.value.box[index] = Math.round(value || 0);
  const box = active.value.box;
  box[2] = Math.min(box[2], width.value - box[0]);
  box[3] = Math.min(box[3], height.value - box[1]);
  if (round.value) {
    const side = Math.min(
      index === 3 ? box[3] : box[2],
      width.value - box[0],
      height.value - box[1]
    );
    box[2] = box[3] = side;
  }
}
function copyPrevious() {
  const previous = frames.value[current.value - 1];
  if (active.value && previous) active.value.box = [...previous.boxes[selected.value]!];
}
async function applyAll() {
  const source = frames.value[current.value];
  if (!source) return;
  try {
    await ElMessageBox.confirm(
      "将当前帧的全部头像位置复制到所有帧，覆盖各帧已有区域（包括隐藏状态）。继续吗？",
      "批量应用"
    );
  } catch {
    return;
  }
  const boxes = source.boxes.map((box): Box => [...box]);
  frames.value.forEach((frame) => {
    frame.boxes = boxes.map((box): Box => [...box]);
  });
}
async function uploadAvatar(event: Event, role: "FROM" | "TO") {
  const input = event.target as HTMLInputElement,
    file = input.files?.[0];
  input.value = "";
  if (!file) return;
  if (file.size > 5 * 1024 * 1024) {
    ElMessage.warning("头像不能超过 5 MB");
    return;
  }
  const reader = new FileReader();
  reader.onload = () => {
    if (role === "FROM") {
      fromAvatar.value = String(reader.result);
      fromAvatarName.value = file.name;
    } else {
      avatar.value = String(reader.result);
      avatarName.value = file.name;
    }
  };
  reader.readAsDataURL(file);
}
async function preview() {
  if (!valid()) return;
  busy.value = true;
  try {
    result.value = (await PetpetAPI.previewDraft(draft())).data.data;
  } finally {
    busy.value = false;
  }
}
async function save() {
  if (!valid()) return;
  if (!frames.value.some((frame) => frame.boxes.some((box) => box[2] > 0 && box[3] > 0))) {
    ElMessage.warning("请至少为一帧画出头像区域");
    return;
  }
  busy.value = true;
  try {
    await PetpetAPI.saveDraft(draft());
  } finally {
    busy.value = false;
  }
}
watch(
  [frames, slots, delay, avatar, fromAvatar],
  () => {
    result.value = undefined;
  },
  { deep: true }
);
function beforeUnload(event: BeforeUnloadEvent) {
  if (frames.value.length) event.preventDefault();
}
onMounted(() => window.addEventListener("beforeunload", beforeUnload));
onBeforeUnmount(() => window.removeEventListener("beforeunload", beforeUnload));
onBeforeRouteLeave(async () => {
  if (!frames.value.length) return true;
  try {
    await ElMessageBox.confirm(
      "离开将丢失当前编辑内容；已保存的模板不受影响。继续吗？",
      "离开编辑器"
    );
    return true;
  } catch {
    return false;
  }
});
</script>

<style scoped>
.petpet-editor {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-height: 0;
  overflow: hidden;
  padding: 16px;
}
.editor-heading,
.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.editor-heading {
  flex: 0 0 auto;
}
.editor-heading > div {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 12px;
}
.editor-heading h2 {
  margin: 0;
  font-size: 20px;
  font-weight: 600;
}
.editor-summary,
.hint {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.hint {
  margin: 8px 0;
}
.editor-grid {
  display: grid;
  grid-template-columns: 260px minmax(0, 1fr) 280px;
  gap: 16px;
  flex: 1;
  min-height: 0;
  min-width: 0;
  align-items: stretch;
}
.editor-panel {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  border-radius: 10px;
}
.editor-panel :deep(.el-card__header) {
  flex: 0 0 auto;
  padding: 14px 16px;
  font-size: 14px;
  font-weight: 600;
}
.editor-panel :deep(.el-card__body) {
  flex: 1;
  min-height: 0;
  min-width: 0;
  padding: 16px;
  overflow-y: auto;
  overflow-x: hidden;
}
.settings-panel :deep(.el-form-item) {
  margin-bottom: 16px;
}
.settings-panel :deep(.el-form-item__label) {
  padding-bottom: 4px;
  font-size: 12px;
}
.settings-panel :deep(.el-divider) {
  margin: 22px 0;
}
.settings-panel :deep(.el-input-number) {
  max-width: 100%;
}
.canvas-panel :deep(.el-card__body) {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.canvas-hint {
  margin: 0;
}
.drawing-stage,
.preview-stage {
  background-color: var(--el-fill-color-blank);
  background-image: repeating-conic-gradient(var(--el-fill-color-light) 0% 25%, transparent 0% 50%);
  background-size: 16px 16px;
  border: 1px solid var(--el-border-color-light);
  border-radius: 8px;
}
.drawing-stage {
  display: flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 auto;
  min-height: 200px;
  padding: 12px;
}
.drawing-stage svg {
  display: block;
  width: auto;
  height: auto;
  max-width: 100%;
  max-height: min(45vh, 480px);
  touch-action: none;
  cursor: crosshair;
  user-select: none;
}
.drawing-stage .avatar-region {
  cursor: move;
}
.slot-toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.slot-toolbar .el-button,
.actions .el-button {
  margin-left: 0;
}
.slot-toolbar .el-button {
  height: 28px;
  padding: 6px 10px;
  font-size: 12px;
}
.box-fields {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
}
.box-fields label {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.box-fields .el-input-number {
  width: 100%;
  min-width: 0;
}
.actions {
  flex-wrap: wrap;
  justify-content: flex-start;
  gap: 8px;
}
.actions .el-button {
  height: 28px;
  padding: 6px 10px;
  font-size: 12px;
}
.filmstrip {
  display: flex;
  gap: 8px;
  flex: 0 0 auto;
  min-width: 0;
  overflow-x: auto;
  padding: 4px 0 10px;
  border-top: 1px solid var(--el-border-color-lighter);
}
.filmstrip button {
  flex: 0 0 64px;
  border: 2px solid var(--el-border-color);
  border-radius: 6px;
  padding: 4px;
  cursor: pointer;
  background: var(--el-bg-color);
  color: var(--el-text-color-primary);
}
.filmstrip button.selected {
  border-color: var(--el-color-primary);
  background: var(--el-color-primary-light-9);
}
.filmstrip img {
  width: 52px;
  height: 52px;
  object-fit: contain;
}
.filmstrip span {
  display: block;
  font-size: 11px;
}
.preview-panel :deep(.el-form-item) {
  margin-bottom: 18px;
}
.preview-panel :deep(.el-form-item__content) {
  min-width: 0;
  width: 100%;
}
.preview-stage {
  display: flex;
  justify-content: center;
  padding: 12px;
  margin: 16px 0 12px;
}
.preview-image {
  display: block;
  max-width: 100%;
  max-height: 340px;
  object-fit: contain;
}
.preview-panel a {
  font-size: 13px;
  color: var(--el-color-primary);
}
input[type="file"] {
  max-width: 100%;
}
.upload-control {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 8px;
  width: 100%;
}
.upload-control .el-button {
  margin-left: 0;
  width: 100%;
  min-width: 0;
  min-height: 36px;
  height: auto;
  padding: 8px 12px;
  white-space: normal;
  line-height: 1.4;
}
.upload-control .el-button :deep(span) {
  white-space: normal;
  overflow-wrap: anywhere;
}
.upload-filename {
  color: var(--el-text-color-secondary);
  font-size: 12px;
  overflow-wrap: anywhere;
}
.petpet-editor,
.petpet-editor :deep(*) {
  scrollbar-color: var(--el-text-color-placeholder) transparent;
  scrollbar-width: thin;
}
.petpet-editor::-webkit-scrollbar-thumb,
.petpet-editor :deep(*::-webkit-scrollbar-thumb) {
  background-color: var(--el-text-color-placeholder) !important;
}
.petpet-editor::-webkit-scrollbar-thumb:hover,
.petpet-editor :deep(*::-webkit-scrollbar-thumb:hover) {
  background-color: var(--el-text-color-secondary) !important;
}
@media (max-width: 1280px) {
  .petpet-editor {
    overflow-y: auto;
  }
  .editor-grid {
    flex: 0 0 auto;
    grid-template-columns: 250px minmax(0, 1fr);
    align-items: start;
  }
  .settings-panel {
    grid-row: span 2;
  }
  .preview-panel {
    grid-column: 2;
  }
  .editor-panel :deep(.el-card__body) {
    overflow: visible;
  }
  .drawing-stage svg {
    max-height: 400px;
  }
}
@media (max-width: 800px) {
  .petpet-editor {
    padding: 12px;
    gap: 12px;
  }
  .editor-grid {
    grid-template-columns: minmax(0, 1fr);
    gap: 12px;
  }
  .settings-panel {
    grid-row: auto;
  }
  .preview-panel {
    grid-column: auto;
  }
  .editor-heading {
    align-items: flex-start;
  }
  .editor-heading > div {
    flex-direction: column;
    gap: 4px;
  }
  .editor-heading h2 {
    font-size: 18px;
  }
  .box-fields {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .drawing-stage {
    min-height: 160px;
    padding: 8px;
  }
  .drawing-stage svg {
    max-height: 360px;
  }
}
</style>
