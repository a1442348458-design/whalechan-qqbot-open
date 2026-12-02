import { request } from "@utils";

const API_PATH = "/monitor/error_log";

const ErrorLogAPI = {
  /** 错误日志分页列表 */
  list(query?: ErrorLogPageQuery) {
    return request<ApiResponse<PageResult<ErrorLogTable>>>({
      url: `${API_PATH}/list`,
      method: "get",
      params: query,
    });
  },

  /** 错误日志详情（含堆栈） */
  detail(id: number) {
    return request<ApiResponse<ErrorLogTable>>({
      url: `${API_PATH}/detail/${id}`,
      method: "get",
    });
  },

  /** 批量删除错误日志 */
  delete(body: number[]) {
    return request<ApiResponse>({
      url: `${API_PATH}/delete`,
      method: "delete",
      data: body,
    });
  },
};

export default ErrorLogAPI;

export interface ErrorLogPageQuery extends PageQuery {
  level?: string;
  exception_type?: string;
  module?: string;
  message?: string;
  created_time?: string[];
}

export interface ErrorLogTable {
  id: number;
  level: string;
  message: string;
  exception_type: string;
  module: string;
  function: string;
  line: number;
  traceback?: string;
  created_time?: string;
}
