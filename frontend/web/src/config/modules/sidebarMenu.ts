/**
 * 左侧菜单展示配置（只影响侧边栏渲染，不动路由、不动数据库、不删任何页面）
 *
 * ## 为什么放在这里
 *
 * 后台菜单来自数据库 `sys_menu`，由 `MenuProcessor` 转成路由后全部注册。
 * 本文件在「渲染侧边栏」这一步做一层筛选：命中的页面平铺成一级菜单，
 * 其余页面仍然注册、仍然能通过 URL / 全局搜索进入——即「隐藏而非删除」。
 *
 * ## 怎么恢复全部菜单
 *
 * 1. 临时恢复（无需重新构建）：浏览器控制台执行
 *    `localStorage.setItem("sidebar-menu-full", "1")` 后刷新页面；
 *    执行 `localStorage.removeItem("sidebar-menu-full")` 后刷新即恢复精简。
 * 2. 永久恢复：把下面的 `enabled` 改成 `false`（或直接删掉本文件与
 *    `store/modules/menu.store.ts` 里的 `buildSidebarMenus` 调用）。
 *
 * @module config/sidebarMenu
 */

export interface SidebarMenuGroup {
  /** 目录的完整路由路径（如 /qqbot），其下所有页面会被平铺成一级菜单 */
  path: string;
  /** 该目录下不展示的页面（完整路径） */
  exclude?: string[];
}

export interface SidebarMenuConfig {
  /** 总开关：false = 完全按数据库菜单原样展示 */
  enabled: boolean;
  /** true = 命中的页面平铺为一级菜单；false = 保留原有父子层级 */
  flatten: boolean;
  /** 单独提到一级的页面（完整路由路径），按数组顺序展示 */
  pages: string[];
  /** 整组展开的目录，按数组顺序展示（排在 pages 之后） */
  groups: SidebarMenuGroup[];
  /** 需要保留的壳层页面（/home、/dashboard 等），默认全部隐藏 */
  keepShell: string[];
}

/**
 * 当前后台的菜单口径：
 * 首页置顶，然后 用户管理、角色管理、QQ机器人全部页面、监控管理（除在线用户），
 * 其余（系统管理其他页、接口/代码/AI/任务管理、移动端壳层）全部隐藏。
 */
export const sidebarMenuConfig: SidebarMenuConfig = {
  enabled: true,
  flatten: true,
  pages: ["/system/user", "/system/role"],
  groups: [{ path: "/qqbot" }, { path: "/monitor", exclude: ["/monitor/online"] }],
  keepShell: ["/home"],
};

/** 运行时覆盖开关（localStorage），用于免构建临时恢复全部菜单 */
export const SIDEBAR_MENU_FULL_KEY = "sidebar-menu-full";
