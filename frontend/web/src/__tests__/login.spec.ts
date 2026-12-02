import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { defineComponent } from "vue";
import { flushPromises, mount } from "@vue/test-utils";
import { createI18n } from "vue-i18n";
import { createPinia } from "pinia";
import ElementPlus from "element-plus";
import zh from "@/locales/langs/zh.json";
import LoginPage from "@/views/module_system/auth/login/index.vue";

const mocks = vi.hoisted(() => ({
  getCaptcha: vi.fn(),
  sliderComplete: vi.fn(),
  login: vi.fn(),
  replace: vi.fn(),
  getConfig: vi.fn(),
}));
vi.mock("@/api/module_system/auth", () => ({
  default: { getCaptcha: mocks.getCaptcha, sliderComplete: mocks.sliderComplete },
}));
vi.mock("@stores", async () => {
  const { defineStore } = await import("pinia");
  return {
    useConfigStore: () => ({ configData: {}, getConfig: mocks.getConfig }),
    useSettingsStore: defineStore("login-test-settings", {
      state: () => ({ isDark: false, showGuide: false }),
    }),
    useAppStore: () => ({ showGuide: vi.fn() }),
    useUserStore: () => ({ isLogin: true, login: mocks.login }),
  };
});
vi.mock("vue-router", async (importOriginal) => ({
  ...(await importOriginal<typeof import("vue-router")>()),
  useRoute: () => ({ query: {}, fullPath: "/login" }),
  useRouter: () => ({ replace: mocks.replace, resolve: (path: string) => ({ path, query: {} }) }),
}));
vi.mock("@utils", () => ({
  Auth: { isLoggedIn: () => false },
  HttpError: class extends Error {},
}));

let wrapper: ReturnType<typeof mount>;
const captcha = (enable = false) => ({
  data: { data: { enable, key: enable ? "captcha-key" : "", img_base: "" } },
});

async function render() {
  wrapper = mount(LoginPage, {
    global: {
      plugins: [
        ElementPlus,
        createPinia(),
        createI18n({ legacy: false, locale: "zh", messages: { zh } }),
      ],
      directives: { ripple: {} },
      stubs: {
        FaAuthTopBar: true,
        FaLoginCenterBackdrop: true,
        FaLoginLeftView: true,
        FaDragVerify: defineComponent({
          emits: ["update:value"],
          template:
            '<button type="button" data-test="verify" @click="$emit(\'update:value\', true)">通过验证</button>',
        }),
      },
    },
  });
  await flushPromises();
}

async function fill() {
  await wrapper.find('input[name="username"]').setValue("operator");
  await wrapper.find('input[name="password"]').setValue(" Strong passphrase! ");
}

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  mocks.getCaptcha.mockResolvedValue(captcha());
  mocks.sliderComplete.mockResolvedValue({});
  mocks.login.mockResolvedValue(undefined);
});
afterEach(() => wrapper?.unmount());

describe("管理员登录", () => {
  it("上次登录标记仍在、但本次浏览器会话没有令牌时，允许重新登录", async () => {
    await render();
    expect(mocks.replace).not.toHaveBeenCalled();
    expect(mocks.getCaptcha).toHaveBeenCalled();
    expect(wrapper.find('button[type="submit"]').attributes("disabled")).toBeUndefined();
  });

  it("账号密码为空，无演示账号或注册、手机、扫码入口，保持登录默认关闭", async () => {
    await render();
    expect((wrapper.find('input[name="username"]').element as HTMLInputElement).value).toBe("");
    expect((wrapper.find('input[name="password"]').element as HTMLInputElement).value).toBe("");
    expect(wrapper.find('input[autocomplete="username"]').exists()).toBe(true);
    expect(wrapper.find('input[autocomplete="current-password"]').exists()).toBe(true);
    expect((wrapper.find('input[type="checkbox"]').element as HTMLInputElement).checked).toBe(
      false
    );
    expect(wrapper.find(".el-select").exists()).toBe(false);
    expect(wrapper.text()).toContain("仅限已授权的管理人员使用");
    for (const label of ["超级管理员", "注册", "手机号登录", "扫码登录", "记住密码"]) {
      expect(wrapper.text()).not.toContain(label);
    }
    expect(mocks.login).not.toHaveBeenCalled();
  });

  it("保留密码中的空格，重复提交仅发送一次，登录成功后清空密码", async () => {
    let resolveLogin!: () => void;
    mocks.login.mockReturnValue(
      new Promise<void>((resolve) => {
        resolveLogin = resolve;
      })
    );
    await render();
    await fill();
    await wrapper.find("form").trigger("submit");
    await flushPromises();
    await wrapper.find("form").trigger("submit");
    await flushPromises();
    expect(mocks.login).toHaveBeenCalledTimes(1);
    expect(mocks.login).toHaveBeenCalledWith(
      expect.objectContaining({
        username: "operator",
        password: " Strong passphrase! ",
        remember: false,
      })
    );
    resolveLogin();
    await flushPromises();
    expect(mocks.replace).toHaveBeenCalledWith({ path: "/", query: {} });
    expect((wrapper.find('input[name="password"]').element as HTMLInputElement).value).toBe("");
  });

  it("只有主动勾选才保持登录", async () => {
    await render();
    await fill();
    await wrapper.find('input[type="checkbox"]').setValue(true);
    await wrapper.find("form").trigger("submit");
    await flushPromises();
    expect(mocks.login).toHaveBeenCalledWith(expect.objectContaining({ remember: true }));
  });

  it("后端要求验证时，等待服务端确认滑块通过后才能登录", async () => {
    mocks.getCaptcha.mockResolvedValue(captcha(true));
    await render();
    await fill();
    await wrapper.find("form").trigger("submit");
    await flushPromises();
    expect(mocks.login).not.toHaveBeenCalled();
    let confirm!: () => void;
    mocks.sliderComplete.mockReturnValue(
      new Promise<void>((resolve) => {
        confirm = resolve;
      })
    );
    await wrapper.find('[data-test="verify"]').trigger("click");
    await wrapper.find("form").trigger("submit");
    await flushPromises();
    expect(mocks.sliderComplete).toHaveBeenCalledWith("captcha-key");
    expect(mocks.login).not.toHaveBeenCalled();
    confirm();
    await flushPromises();
    await wrapper.find("form").trigger("submit");
    await flushPromises();
    expect(mocks.login).toHaveBeenCalledTimes(1);
  });

  it("验证配置加载失败时阻止提交，允许重试恢复", async () => {
    mocks.getCaptcha.mockRejectedValue(new Error("offline"));
    await render();
    await fill();
    await wrapper.find("form").trigger("submit");
    await flushPromises();
    expect(mocks.login).not.toHaveBeenCalled();
    expect(wrapper.find('[role="alert"]').text()).toContain("登录验证加载失败");
    mocks.getCaptcha.mockResolvedValue(captcha());
    await wrapper.find('[role="alert"] button').trigger("click");
    await flushPromises();
    await wrapper.find("form").trigger("submit");
    await flushPromises();
    expect(mocks.login).toHaveBeenCalledTimes(1);
  });
});
