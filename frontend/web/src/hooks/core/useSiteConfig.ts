/**
 * useSiteConfig - 站点配置初始化（标题 + favicon）。
 *
 * 从 configStore 拉取系统配置，同步到浏览器标题和 favicon。
 * 通过 watch 响应配置变更<｜image｜>（如管理员在后台修改后重新拉取时自动更新）。
 *
 * 应在 App.vue 的 onMounted 中调用。
 */

import { watch } from "vue";
import { useConfigStore } from "@stores";

const updateFavicon = (url: string) => {
  let link = document.querySelector<HTMLLinkElement>('link[rel="icon"], link[rel="shortcut icon"]');
  if (!link) {
    link = document.createElement("link");
    link.rel = "icon";
    document.head.appendChild(link);
  }
  link.href = url;
};

export function useSiteConfig() {
  const configStore = useConfigStore();

  /** 替换 document.title 中的站点名后缀 */
  const applyConfig = () => {
    const { sys_name, favicon } = configStore.configData;
    if (!sys_name?.config_value) return;
    const siteName = sys_name.config_value.trim();
    const existing = document.title;
    const dashIdx = existing.lastIndexOf(" - ");
    document.title = dashIdx > 0 ? `${existing.slice(0, dashIdx)} - ${siteName}` : siteName;
    if (favicon?.config_value) updateFavicon(favicon.config_value);
  };

  /**
   * 初始化：先用持久化缓存渲染，再强制拉取一次最新配置
   *
   * 缓存里的 sys_name / logo 可能在后台被改过，只读缓存会让站点名长期停留在旧值，
   * 因此这里 force 拉取；失败时保留缓存，不阻塞启动。
   */
  const initSiteConfig = async () => {
    try {
      await configStore.getConfig(true);
      applyConfig();
    } catch (error) {
      console.error("[SiteConfig] 获取配置失败:", error);
    }
  };

  /** 配置更新后自动同步（管理员后台修改配置后重新拉取时） */
  watch(
    () => configStore.configData,
    () => applyConfig(),
    { deep: false }
  );

  return { initSiteConfig };
}
