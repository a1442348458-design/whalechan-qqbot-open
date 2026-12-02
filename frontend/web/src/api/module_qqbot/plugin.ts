import { request } from "@utils";

const API_PATH = "/qqbot";

/** 插件命令信息 */
export interface QqBotPluginCommand {
  name: string;
  help: string;
  usage: string;
}

/** 插件 AI 工具信息 */
export interface QqBotPluginTool {
  name: string;
  description: string;
}

/** 插件信息 */
export interface QqBotPlugin {
  name: string;
  title: string;
  version: string;
  description: string;
  author: string;
  enabled: boolean;
  as_tool: boolean;
  /** 名单模式：blacklist=黑名单（默认，名单内不可用） whitelist=白名单（仅名单内可用） */
  scope_mode: "blacklist" | "whitelist";
  /** 是否已加载到运行时（false=已卸载，目录仍在，可点击「加载」恢复） */
  loaded: boolean;
  source_dir: string;
  commands: QqBotPluginCommand[];
  tools: QqBotPluginTool[];
}

/** 插件状态更新参数（enabled / as_tool / scope_mode 至少传一项） */
export interface QqBotPluginStateForm {
  enabled?: boolean;
  as_tool?: boolean;
  scope_mode?: "blacklist" | "whitelist";
}

export const PluginAPI = {
  /** 插件列表 */
  getPlugins() {
    return request<ApiResponse<QqBotPlugin[]>>({
      url: `${API_PATH}/plugin/list`,
      method: "get",
    });
  },

  /** 更新插件状态（启用 / 是否作为 AI 工具 / 名单模式） */
  updatePluginState(name: string, body: QqBotPluginStateForm) {
    return request<ApiResponse>({
      url: `${API_PATH}/plugin/${name}/state`,
      method: "put",
      data: body,
    });
  },

  /** 热重载全部插件 */
  reloadAllPlugins() {
    return request<ApiResponse<{ unloaded: string[]; loaded: string[]; total: number }>>({
      url: `${API_PATH}/plugin/reload`,
      method: "post",
    });
  },

  /** 热重载单个插件 */
  reloadPlugin(name: string) {
    return request<ApiResponse>({
      url: `${API_PATH}/plugin/${name}/reload`,
      method: "post",
    });
  },

  /** 热卸载插件 */
  unloadPlugin(name: string) {
    return request<ApiResponse>({
      url: `${API_PATH}/plugin/${name}/unload`,
      method: "post",
    });
  },
};

export default PluginAPI;
