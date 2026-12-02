import { request } from "@utils";

const API_PATH = "/qqbot";

/** 访问名单条目（插件级黑/白名单 + 系统级黑名单） */
export interface QqBotAccessRule {
  id: number;
  /** 名单层级：plugin=插件级 global=系统级黑名单 */
  scope: "plugin" | "global";
  /** 插件名（系统级为空） */
  plugin_name: string;
  target_type: "group" | "private";
  target_id: number;
  remark: string;
  created_time?: string;
}

/** 名单查询参数 */
export interface QqBotAccessQuery {
  page_no?: number;
  page_size?: number;
  scope?: "plugin" | "global";
  plugin_name?: string;
  target_type?: "group" | "private";
  target_id?: number;
  remark?: string;
}

/** 名单添加参数 */
export interface QqBotAccessForm {
  scope: "plugin" | "global";
  plugin_name?: string;
  target_type: "group" | "private";
  target_id: number;
  remark?: string;
}

export const AccessAPI = {
  /** 名单分页列表（scope=plugin 插件级 / global 系统级；默认 plugin） */
  listAccessRules(query: QqBotAccessQuery) {
    return request<ApiResponse<PageResult<QqBotAccessRule>>>({
      url: `${API_PATH}/access/list`,
      method: "get",
      params: query,
    });
  },

  /** 添加名单（群/人分开，插件级或系统级） */
  createAccessRule(body: QqBotAccessForm) {
    return request<ApiResponse<QqBotAccessRule>>({
      url: `${API_PATH}/access/create`,
      method: "post",
      data: body,
    });
  },

  /** 删除名单（批量） */
  deleteAccessRules(ids: number[]) {
    return request<ApiResponse>({
      url: `${API_PATH}/access/delete`,
      method: "delete",
      data: ids,
    });
  },
};

export default AccessAPI;
