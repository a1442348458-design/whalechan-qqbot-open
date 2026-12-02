<!-- 登录页：顶栏固定；仅插画列与表单区随布局切换 -->
<template>
  <div class="login-page-root flex h-screen w-full flex-col overflow-hidden" :style="loginBgStyle">
    <FaLoginCenterBackdrop v-if="panelAlign === 'center'" viewport-fixed />
    <FaAuthTopBar v-model:panel-align="panelAlign" />

    <div
      class="login-auth-split relative z-1 flex min-h-0 flex-1 overflow-hidden"
      :class="`login-auth-split--${panelAlign}`"
    >
      <div
        v-if="panelAlign !== 'center'"
        class="login-auth-split__col login-auth-split__col--illustration"
      >
        <FaLoginLeftView hide-top-branding />
      </div>

      <div
        class="login-auth-split__col login-auth-split__col--form login-page-panel relative flex min-h-0 min-w-0 flex-col"
        :class="panelAlign === 'center' ? 'bg-transparent' : 'bg-(--el-bg-color-page)'"
      >
        <div
          class="login-page-panel__main relative z-1 flex min-h-0 flex-1 flex-col overflow-hidden px-5 pb-2 pt-14 md:px-10 md:pt-18"
        >
          <ElScrollbar>
            <div
              class="login-page-panel__scroll pb-6"
              :class="panelAlign === 'center' && 'login-page-panel__scroll--centered'"
            >
              <div
                class="login-panel-align-row flex w-full items-center justify-center max-sm:min-h-0"
                :class="
                  panelAlign === 'center'
                    ? 'min-h-0 flex-1 py-4'
                    : 'min-h-[min(720px,calc(100vh-13rem))]'
                "
              >
                <div class="auth-right-wrap">
                  <div class="form">
                    <div class="form-intro">
                      <h3 class="title">{{ panelTitle }}</h3>
                      <p class="sub-title">{{ panelSubTitle }}</p>
                    </div>

                    <FaLoginAccountForm
                      ref="accountFormRef"
                      v-model:is-passing="isPassing"
                      v-model:is-click-pass="isClickPass"
                      :login-form="loginForm"
                      :rules="rules"
                      :captcha-state="captchaState"
                      :captcha-ready="captchaReady"
                      :code-loading="codeLoading"
                      :form-key="formKey"
                      :is-dark="isDark"
                      :drag-verify-text-color="dragVerifyTextColor"
                      :loading="loading"
                      @submit="handleSubmit"
                      @get-captcha="getCaptcha"
                    />
                  </div>
                </div>
              </div>
            </div>
          </ElScrollbar>
        </div>

        <footer
          class="login-page-footer login-page-footer--pinned shrink-0 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-3"
          :class="panelAlign === 'center' && 'login-page-footer--floating-layout'"
        >
          <div class="login-footer-text text-sm">
            <div class="login-footer-row">
              <a
                :href="configStore.configData?.git_code?.config_value || '#'"
                target="_blank"
                rel="noopener noreferrer"
                class="login-page-footer__link"
              >
                {{ configStore.configData?.copyright?.config_value || "" }}
              </a>
            </div>
            <span class="login-page-footer__sep login-footer-sep-center">|</span>
            <div class="login-footer-row">
              <a
                :href="configStore.configData?.help_doc?.config_value || '#'"
                target="_blank"
                rel="noopener noreferrer"
                class="login-page-footer__link"
              >
                帮助
              </a>
              <span class="login-page-footer__sep">|</span>
              <a
                :href="configStore.configData?.privacy?.config_value || '#'"
                target="_blank"
                rel="noopener noreferrer"
                class="login-page-footer__link"
              >
                隐私
              </a>
              <span class="login-page-footer__sep">|</span>
              <a
                :href="configStore.configData?.clause?.config_value || '#'"
                target="_blank"
                rel="noopener noreferrer"
                class="login-page-footer__link"
              >
                条款
              </a>
              <span
                v-if="configStore.configData?.keep_record?.config_value"
                class="login-page-footer__sep"
                >|</span
              >
              <span
                v-if="configStore.configData?.keep_record?.config_value"
                class="login-page-footer__record"
              >
                {{ configStore.configData.keep_record.config_value }}
              </span>
            </div>
          </div>
        </footer>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onActivated, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";
import { useI18n } from "vue-i18n";
import { storeToRefs } from "pinia";
import { useRoute, useRouter, type LocationQuery, type RouteLocationRaw } from "vue-router";
import AuthAPI, { type CaptchaInfo, type LoginFormData } from "@/api/module_system/auth";
import { useConfigStore, useAppStore, useSettingsStore, useUserStore } from "@stores";
import { Auth, HttpError } from "@utils";
import { ElNotification, type FormRules } from "element-plus";
import { useLoginPanelAlign } from "./components/composables/useLoginPanelAlign";
import FaLoginAccountForm from "./components/forms/FaLoginAccountForm.vue";

defineOptions({ name: "Login" });

const configStore = useConfigStore();
const settingStore = useSettingsStore();
const appStore = useAppStore();
const userStore = useUserStore();
const { isDark } = storeToRefs(settingStore);
const { t, locale } = useI18n();
const router = useRouter();
const route = useRoute();
const { panelAlign } = useLoginPanelAlign();
const panelTitle = computed(() => t("login.title"));
const panelSubTitle = computed(() => t("login.subTitle"));
const dragVerifyTextColor = computed(() =>
  isDark.value ? "rgba(255, 255, 255, 0.45)" : "var(--fa-gray-700)"
);
const formKey = ref(0);
const isPassing = ref(false);
const isClickPass = ref(false);
const loading = ref(false);
const codeLoading = ref(false);
const captchaReady = ref(false);
const accountFormRef = ref<InstanceType<typeof FaLoginAccountForm> | null>(null);
const loginForm = reactive<LoginFormData>({
  username: "",
  password: "",
  captcha_key: "",
  remember: false,
  login_type: "PC端",
});
const captchaState = reactive<CaptchaInfo>({ enable: false, key: "", img_base: "" });
const loginBgStyle = computed(() => {
  const bg = configStore.configData?.login_bg?.config_value?.trim();
  return bg
    ? { backgroundImage: `url(${bg})`, backgroundSize: "cover", backgroundPosition: "center" }
    : {};
});
const rules = computed<FormRules>(() => ({
  username: [{ required: true, trigger: "blur", message: t("login.message.username.required") }],
  password: [
    { required: true, trigger: "blur", message: t("login.message.password.required") },
    { min: 6, trigger: "blur", message: t("login.message.password.min") },
  ],
}));

watch(locale, () => {
  formKey.value++;
});

async function getCaptcha() {
  if (codeLoading.value) return;
  codeLoading.value = true;
  captchaReady.value = false;
  isPassing.value = false;
  isClickPass.value = false;
  accountFormRef.value?.resetDragVerify?.();
  try {
    const { data } = await AuthAPI.getCaptcha();
    loginForm.captcha_key = data.data.key;
    Object.assign(captchaState, data.data);
    captchaReady.value = true;
  } catch {
    loginForm.captcha_key = "";
  } finally {
    codeLoading.value = false;
  }
}

watch(isPassing, async (passed) => {
  if (!passed || !captchaState.enable || !loginForm.captcha_key) return;
  // 登录仅使用服务端确认过的验证结果。
  captchaReady.value = false;
  try {
    await AuthAPI.sliderComplete(loginForm.captcha_key);
    captchaReady.value = true;
  } catch {
    await getCaptcha();
  }
});

function resolveRedirectTarget(query: LocationQuery): RouteLocationRaw {
  const rawRedirect = (query.redirect as string) || "/";
  try {
    const resolved = router.resolve(rawRedirect);
    return { path: resolved.path, query: resolved.query };
  } catch {
    return { path: "/" };
  }
}

onMounted(async () => {
  await configStore.getConfig(true);
  if (Auth.isLoggedIn()) {
    await router.replace(resolveRedirectTarget(route.query));
    return;
  }
  await getCaptcha();
});
onActivated(getCaptcha);
onBeforeUnmount(() => {
  loginForm.password = "";
});
watch(() => route.fullPath, getCaptcha);

const handleSubmit = async () => {
  if (!accountFormRef.value || loading.value || !captchaReady.value) return;
  loading.value = true;
  try {
    if (!(await accountFormRef.value.validate?.())) return;
    if (captchaState.enable && !isPassing.value) {
      isClickPass.value = true;
      return;
    }
    await userStore.login({ ...loginForm });
    loginForm.password = "";
    await router.replace(resolveRedirectTarget(route.query));
    if (settingStore.showGuide) appStore.showGuide(true);
  } catch (error) {
    formKey.value++;
    await getCaptcha();
    if (!(error instanceof HttpError)) {
      console.error("[Login] Unexpected error:", error);
      ElNotification({
        title: t("login.errorTitle"),
        message: error instanceof Error ? error.message : String(error),
        type: "error",
      });
    }
  } finally {
    loading.value = false;
  }
};
</script>
