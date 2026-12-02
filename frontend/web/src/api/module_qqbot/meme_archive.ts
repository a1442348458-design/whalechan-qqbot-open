import { request, type ExtendedRequestConfig } from "@utils";

const API_PATH = "/qqbot/meme-archive";

export interface MemeImage {
  id: string;
  filename: string;
  size: number;
  media_type: string;
  created_time: string;
}

export interface MemeListItem extends MemeImage {
  thumbnail: string | null;
}

export interface MemeQuery extends PageQuery {
  keyword?: string;
}

export default {
  list(params: MemeQuery) {
    return request.get<ApiResponse<PageResult<MemeListItem>>>(`${API_PATH}/list`, { params });
  },

  upload(file: File) {
    const data = new FormData();
    data.append("file", file);
    const config: ExtendedRequestConfig = { showSuccessMessage: false, timeout: 120_000 };
    return request.post<ApiResponse<MemeImage>>(`${API_PATH}/upload`, data, config);
  },

  original(id: string, signal?: AbortSignal) {
    return request.get<Blob>(`${API_PATH}/${id}/original`, {
      responseType: "blob",
      signal,
    });
  },

  remove(id: string) {
    return request.delete<ApiResponse<null>>(`${API_PATH}/${id}`);
  },
};
