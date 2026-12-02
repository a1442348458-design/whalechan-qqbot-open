import { request } from "@utils";

const API_PATH = "/qqbot/trpg";

/** TRPG 剧本 */
export interface TrpgScenario {
  id: number;
  name: string;
  system: "dnd5e" | "coc7e" | "custom" | string;
  tone: string;
  summary: string;
  outline: string;
  world_setting: string;
  system_prompt: string;
  creator_user_id?: number;
  enabled: boolean;
  created_time?: string;
}

/** 剧本查询参数 */
export interface TrpgScenarioQuery extends PageQuery {
  name?: string;
  system?: string;
  enabled?: boolean;
}

/** 剧本创建/更新参数 */
export interface TrpgScenarioForm {
  name: string;
  system?: string;
  tone?: string;
  summary?: string;
  outline?: string;
  world_setting?: string;
  system_prompt?: string;
  enabled?: boolean;
}

export const TrpgAPI = {
  /** 剧本分页列表 */
  list(query?: TrpgScenarioQuery) {
    return request<ApiResponse<PageResult<TrpgScenario>>>({
      url: `${API_PATH}/scenario/list`,
      method: "get",
      params: query,
    });
  },

  /** 新增剧本 */
  create(data: TrpgScenarioForm) {
    return request<ApiResponse<number>>({
      url: `${API_PATH}/scenario`,
      method: "post",
      data,
    });
  },

  /** 修改剧本 */
  update(id: number, data: TrpgScenarioForm) {
    return request<ApiResponse>({
      url: `${API_PATH}/scenario/${id}`,
      method: "put",
      data,
    });
  },

  /** 批量删除剧本 */
  delete(ids: number[]) {
    return request<ApiResponse>({
      url: `${API_PATH}/scenario/delete`,
      method: "delete",
      data: ids,
    });
  },
};

export default TrpgAPI;
