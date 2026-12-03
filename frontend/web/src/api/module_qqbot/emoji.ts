import { request } from "@utils";

const API_PATH = "/qqbot";

/** 表情包条目 */
export interface EmojiDetails {
  description: string;
  ocr: string;
  tone: string;
  usage: string;
  avoid: string;
  status: "ready" | "pending" | "rejected";
  enabled: boolean;
  confidence?: number | null;
  duplicate_of?: string;
}
export interface QqBotEmoji extends EmojiDetails {
  /** 文件名（插件 images/ 目录下） */
  file: string;
  /** 原图内容的 MD5 编号 */
  image_md5?: string;
  /** 表情含义（如：笑、疑问、生气） */
  meaning: string;
  /** 补充关键词标签 */
  tags: string[];
  /** 图片 base64 data URL（预览用） */
  data_url: string;
  source: "upload" | "collected";
  source_group_id?: number | null;
  source_user_id?: number | null;
}

export interface QqBotEmojiQuery {
  keyword?: string;
  source?: string;
  configured?: boolean;
  status?: string;
  page_no?: number;
  page_size?: number;
}

/** 表情包含义配置保存参数 */
export interface QqBotEmojiForm extends Partial<EmojiDetails> {
  file: string;
  meaning: string;
  tags: string[];
}

export const EmojiAPI = {
  analyzeEmoji(file: string) {
    return request<ApiResponse<EmojiDetails & { meaning: string; tags: string[] }>>({
      url: `${API_PATH}/emoji/analyze`,
      method: "post",
      data: { file },
      timeout: 90000,
    });
  },
  /** 表情包列表（含 base64 预览） */
  listEmojis(query: QqBotEmojiQuery = {}) {
    return request<ApiResponse<{ emojis: QqBotEmoji[]; total: number }>>({
      url: `${API_PATH}/emoji/list`,
      method: "get",
      params: query,
    });
  },

  /** 上传表情包图片（保存到插件 images/ 目录） */
  uploadEmoji(file: File) {
    const formData = new FormData();
    formData.append("file", file);
    return request<ApiResponse<{ file: string; image_md5: string; already_exists: boolean }>>({
      url: `${API_PATH}/emoji/upload`,
      method: "post",
      data: formData,
      timeout: 90000,
      headers: { "Content-Type": "multipart/form-data" },
    });
  },

  /** 保存/更新表情含义配置 */
  saveEmoji(body: QqBotEmojiForm) {
    return request<ApiResponse>({
      url: `${API_PATH}/emoji/save`,
      method: "post",
      data: body,
    });
  },

  /** 删除表情包（图片 + 配置） */
  deleteEmoji(file: string) {
    return request<ApiResponse>({
      url: `${API_PATH}/emoji/delete`,
      method: "delete",
      data: { file },
    });
  },
};

export default EmojiAPI;
