import { request } from "@utils";

const API_PATH = "/qqbot";

/** 定时订阅 */
export interface QqBotSubscription {
  id: number;
  name: string;
  owner_user_id: number;
  target_type: "group" | "private";
  target_id: number;
  command: string;
  args: string;
  cron: string;
  schedule_text: string;
  enabled: boolean;
  last_run_time?: string | null;
  last_result: string;
  run_count: number;
  created_time?: string;
}

export type SubscriptionReportCommand = "日报" | "周报";

export interface QqBotSubscriptionReportSummary {
  id: string;
  report_command: SubscriptionReportCommand;
  group_count: number;
  subscription_count: number;
  enabled_count: number;
}

export type QqBotSubscriptionOverviewRow = QqBotSubscription | QqBotSubscriptionReportSummary;

/** 订阅查询参数 */
export interface QqBotSubscriptionQuery {
  page_no?: number;
  page_size?: number;
  order_by?: string;
  name?: string;
  command?: string;
  report_command?: SubscriptionReportCommand;
  /** 插件名（按插件筛选订阅） */
  plugin?: string;
  owner_user_id?: number;
  target_type?: "group" | "private";
  target_id?: number;
  enabled?: boolean;
  /** 最近执行时间范围 [开始, 结束]（YYYY-MM-DD HH:mm:ss） */
  last_run_time?: string[];
}

/** 订阅「立即执行」结果 */
export interface QqBotSubscriptionRunResult {
  ok: boolean;
  reply: string;
  error: string;
}

/** 机器人加入的群（用于订阅页「群聊名称」筛选） */
export interface QqBotGroup {
  group_id: number;
  group_name: string;
  member_count?: number;
}

export const SubscriptionAPI = {
  /** 订阅总览，按类型合并群日报和周报 */
  listOverview(query: QqBotSubscriptionQuery) {
    return request<ApiResponse<PageResult<QqBotSubscriptionOverviewRow>>>({
      url: `${API_PATH}/subscription/overview`,
      method: "get",
      params: query,
    });
  },

  /** 订阅分页列表 */
  listSubscriptions(query: QqBotSubscriptionQuery) {
    return request<ApiResponse<PageResult<QqBotSubscription>>>({
      url: `${API_PATH}/subscription/list`,
      method: "get",
      params: query,
    });
  },

  /** 启用/停用订阅 */
  updateSubscriptionState(id: number, enabled: boolean) {
    return request<ApiResponse>({
      url: `${API_PATH}/subscription/${id}/state`,
      method: "put",
      data: { enabled },
    });
  },

  /** 删除订阅（批量） */
  deleteSubscriptions(ids: number[]) {
    return request<ApiResponse>({
      url: `${API_PATH}/subscription/delete`,
      method: "delete",
      data: ids,
    });
  },

  /** 立即执行一次订阅 */
  runSubscription(id: number) {
    return request<ApiResponse<QqBotSubscriptionRunResult>>({
      url: `${API_PATH}/subscription/${id}/run`,
      method: "post",
    });
  },

  /** 机器人加入的群列表（订阅页「群聊名称」筛选下拉） */
  getGroups() {
    return request<ApiResponse<QqBotGroup[]>>({
      url: `${API_PATH}/groups`,
      method: "get",
    });
  },
};

export default SubscriptionAPI;
