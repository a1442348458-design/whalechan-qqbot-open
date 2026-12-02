/**
 * 菜单状态管理模块
 *
 * 提供菜单数据和动态路由的状态管理
 *
 * ## 主要功能
 *
 * - 菜单列表存储和管理
 * - 首页路径配置
 * - 动态路由注册和移除
 * - 路由移除函数管理
 * - 菜单宽度配置
 *
 * ## 使用场景
 *
 * - 动态菜单加载和渲染
 * - 路由权限控制
 * - 首页路径动态设置
 * - 登出时清理动态路由
 *
 * ## 工作流程
 *
 * 1. 获取菜单数据（前端/后端模式）
 * 2. 设置菜单列表和首页路径
 * 3. 注册动态路由并保存移除函数
 * 4. 登出时调用移除函数清理路由
 *
 * @module store/modules/menu.store
 * @author FastapiAdmin Team
 */
import { defineStore } from "pinia";
import { ref, computed } from "vue";
import type { AppRouteRecord } from "@/types/router";
import { getFirstMenuPath } from "@utils";
import { HOME_PAGE_PATH } from "@/router";
import { mergeShellRoutesIntoMenu } from "@/router/MenuProcessor";
import { SIDEBAR_MENU_FULL_KEY, sidebarMenuConfig } from "@/config/modules/sidebarMenu";

/**
 * 递归按完整路径索引菜单节点（父级路径已在 MenuProcessor 里拼成绝对路径）
 */
function indexMenuTree(items: AppRouteRecord[], index: Map<string, AppRouteRecord>): void {
  for (const item of items) {
    const path = String(item.path ?? "").trim();
    if (path && !index.has(path)) index.set(path, item);
    if (item.children?.length) indexMenuTree(item.children, index);
  }
}

/**
 * 取出目录下所有可点击页面（目录节点本身不进菜单，逐层展开）
 */
function collectLeafMenus(node: AppRouteRecord, out: AppRouteRecord[]): void {
  const children = node.children ?? [];
  if (children.length === 0) {
    if (!node.meta?.isHide) out.push(node);
    return;
  }
  for (const child of children) collectLeafMenus(child, out);
}

/** 复制成一级菜单项：保留 component（侧边栏据此判断能否点击），去掉 children */
function toTopLevelMenu(node: AppRouteRecord): AppRouteRecord {
  return { ...node, meta: { ...node.meta }, children: undefined };
}

/** 是否被 localStorage 临时恢复开关覆盖 */
function isSidebarMenuFullRestored(): boolean {
  try {
    return (
      typeof window !== "undefined" && window.localStorage.getItem(SIDEBAR_MENU_FULL_KEY) === "1"
    );
  } catch {
    return false;
  }
}

/**
 * 生成侧边栏展示用的菜单列表
 *
 * 只做「展示层筛选」：命中的页面按配置平铺为一级菜单，未命中的页面仍保留
 * 在 `menuList` 与已注册路由中，页面可直接通过 URL / 全局搜索访问。
 */
function buildSidebarMenus(menus: AppRouteRecord[]): AppRouteRecord[] {
  if (!sidebarMenuConfig.enabled || isSidebarMenuFullRestored()) return menus;

  const index = new Map<string, AppRouteRecord>();
  indexMenuTree(menus, index);

  const picked: AppRouteRecord[] = [];
  const seen = new Set<string>();
  const push = (node: AppRouteRecord) => {
    const path = String(node.path ?? "").trim();
    if (!path || seen.has(path) || node.meta?.isHide) return;
    seen.add(path);
    picked.push(toTopLevelMenu(node));
  };

  // 1) 保留的壳层页面（如 /home）——置顶，作为入口
  for (const path of sidebarMenuConfig.keepShell) {
    const node = index.get(path);
    if (node) push(node);
  }

  // 2) 单独提到一级的页面
  for (const path of sidebarMenuConfig.pages) {
    const node = index.get(path);
    if (node) push(node);
  }

  // 3) 整组展开的目录
  for (const group of sidebarMenuConfig.groups) {
    const dir = index.get(group.path);
    if (!dir) continue;
    const excluded = new Set(group.exclude ?? []);
    const leaves: AppRouteRecord[] = [];
    collectLeafMenus(dir, leaves);

    if (!sidebarMenuConfig.flatten) {
      const children = leaves
        .filter((leaf) => !excluded.has(String(leaf.path ?? "")))
        .map(toTopLevelMenu);
      const path = String(dir.path ?? "").trim();
      if (path && children.length > 0 && !seen.has(path)) {
        seen.add(path);
        picked.push({ ...dir, meta: { ...dir.meta }, children });
      }
      continue;
    }

    for (const leaf of leaves) {
      if (excluded.has(String(leaf.path ?? ""))) continue;
      push(leaf);
    }
  }

  // 兜底：筛选后为空（如角色权限不足）时不要给出空白侧边栏
  return picked.length > 0 ? picked : menus;
}

/**
 * 菜单状态管理
 * 管理应用的菜单列表、首页路径、菜单宽度和动态路由移除函数
 */
export const useMenuStore = defineStore(
  "menuStore",
  () => {
    /** 首页路径 */
    const homePath = ref(HOME_PAGE_PATH);
    /** 菜单列表 */
    const menuList = ref<AppRouteRecord[]>([]);
    /** 菜单宽度 */
    const menuWidth = ref("");
    /** 存储路由移除函数的数组 */
    const removeRouteFns = ref<(() => void)[]>([]);

    /**
     * 可见菜单列表（侧边栏实际渲染的数据）
     *
     * 由 `config/modules/sidebarMenu.ts` 决定展示哪些页面、是否平铺成一级；
     * 仅影响渲染，`menuList` 与已注册路由保持完整，页面随时可恢复。
     */
    const visibleMenus = computed(() => buildSidebarMenus(menuList.value));

    /**
     * 设置菜单列表
     * @param list 菜单路由记录数组
     */
    const setMenuList = (list: AppRouteRecord[]) => {
      const merged = mergeShellRoutesIntoMenu(list);
      menuList.value = merged;
      setHomePath(HOME_PAGE_PATH || getFirstMenuPath(merged));
    };

    /**
     * 获取首页路径
     * @returns 首页路径字符串
     */
    const getHomePath = () => homePath.value;

    /**
     * 设置主页路径
     * @param path 主页路径
     */
    const setHomePath = (path: string) => {
      homePath.value = path;
    };

    /**
     * 添加路由移除函数
     * @param fns 要添加的路由移除函数数组
     */
    const addRemoveRouteFns = (fns: (() => void)[]) => {
      removeRouteFns.value.push(...fns);
    };

    /**
     * 移除所有动态路由
     * 执行所有存储的路由移除函数并清空数组
     */
    const removeAllDynamicRoutes = () => {
      removeRouteFns.value.forEach((fn) => fn());
      removeRouteFns.value = [];
    };

    /**
     * 清空路由移除函数数组
     */
    const clearRemoveRouteFns = () => {
      removeRouteFns.value = [];
    };

    return {
      menuList,
      visibleMenus,
      menuWidth,
      removeRouteFns,
      setMenuList,
      getHomePath,
      setHomePath,
      addRemoveRouteFns,
      removeAllDynamicRoutes,
      clearRemoveRouteFns,
    };
  },
  {
    persist: {
      pick: ["homePath", "menuWidth"],
    },
  }
);
