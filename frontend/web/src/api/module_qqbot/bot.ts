import { request } from "@utils";

const API_PATH = "/qqbot";

/** QQ 机器人模块状态 */
export interface QqBotStatus {
  enabled: boolean;
  started: boolean;
  self_id: number;
  plugin_dir: string;
  plugin_total: number;
  plugin_enabled: number;
  tool_total: number;
  command_total: number;
  ai_enabled: boolean;
  ai_configured: boolean;
}

export interface AiApiProfile {
  id: string;
  name: string;
  enabled: boolean;
  provider: "openai" | "google_genai" | "anthropic";
  model: string;
  base_url: string;
  api_key: string;
  tools_enabled: boolean;
  use_temperature: boolean;
  temperature: number;
  request_timeout: number;
  configured?: boolean;
  health?: string;
  last_error?: string;
  retry_after_seconds?: number;
}

export interface ImageEditProfile {
  id: string;
  name: string;
  enabled: boolean;
  provider: "seedream" | "gemini" | "openai" | "cloudflare";
  model: string;
  base_url: string;
  request_timeout: number;
  configured: boolean;
}

export interface ImageEditConfig {
  revision: number;
  active_profile_id: string;
  auto_failover: boolean;
  profiles: ImageEditProfile[];
}

type ImageEditConfigForm = Omit<ImageEditConfig, "profiles"> & {
  profiles: (Omit<ImageEditProfile, "configured"> & { api_key?: string })[];
};

/** 机器人配置（api_key 为脱敏值） */
export interface QqBotAiConfig {
  api_profiles?: AiApiProfile[];
  active_profile_id?: string;
  auto_failover?: boolean;
  runtime_profile_id?: string;
  bot_name: string;
  bot_qq: number;
  owner_qq: number;
  auto_reply_probability: number;
  context_message_count: number;
  enabled: boolean;
  provider: "openai" | "google_genai" | "anthropic";
  tools_enabled: boolean;
  use_temperature: boolean;
  model: string;
  base_url: string;
  api_key: string;
  temperature: number;
  ai_timeout: number;
  system_prompt: string;
  configured: boolean;
  updated_time?: string | null;
}

/** 机器人配置保存参数（不传的字段保持不变；api_key 留空表示不修改） */
export interface QqBotAiConfigForm {
  api_profiles?: AiApiProfile[];
  active_profile_id?: string;
  auto_failover?: boolean;
  bot_name?: string;
  bot_qq?: number;
  owner_qq?: number;
  auto_reply_probability?: number;
  context_message_count?: number;
  enabled?: boolean;
  provider?: "openai" | "google_genai" | "anthropic";
  tools_enabled?: boolean;
  use_temperature?: boolean;
  model?: string;
  base_url?: string;
  api_key?: string;
  temperature?: number;
  ai_timeout?: number;
  system_prompt?: string;
}

/** AI 连通性测试结果 */
export interface QqBotAiTestResult {
  ok: boolean;
  reply: string;
  error: string;
}

/** AI 人格预设 */
export interface QqBotPersona {
  id: number;
  name: string;
  prompt: string;
  is_active: boolean;
  updated_time?: string | null;
}

export const BotAPI = {
  /** 模块状态 */
  getStatus() {
    return request<ApiResponse<QqBotStatus>>({
      url: `${API_PATH}/status`,
      method: "get",
    });
  },

  /** 读取 AI 配置 */
  getAiConfig() {
    return request<ApiResponse<QqBotAiConfig>>({
      url: `${API_PATH}/ai/config`,
      method: "get",
    });
  },

  /** 保存 AI 配置 */
  saveAiConfig(body: QqBotAiConfigForm) {
    return request<ApiResponse>({
      url: `${API_PATH}/ai/config`,
      method: "put",
      data: body,
    });
  },

  getImageEditConfig() {
    return request<ApiResponse<ImageEditConfig>>({
      url: `${API_PATH}/image-edit/config`,
      method: "get",
    });
  },

  saveImageEditConfig(body: ImageEditConfigForm) {
    return request<ApiResponse<ImageEditConfig>>({
      url: `${API_PATH}/image-edit/config`,
      method: "put",
      data: body,
    });
  },

  /** 测试 AI 连通性 */
  testAi(message = "你好，请用一句话自我介绍", profileId?: string) {
    return request<ApiResponse<QqBotAiTestResult>>({
      url: `${API_PATH}/ai/test`,
      method: "post",
      data: { message, profile_id: profileId },
    });
  },

  /** 人格预设列表 */
  listPersonas() {
    return request<ApiResponse<QqBotPersona[]>>({
      url: `${API_PATH}/persona/list`,
      method: "get",
    });
  },

  /** 创建人格预设 */
  createPersona(body: { name: string; prompt: string }) {
    return request<ApiResponse<number>>({
      url: `${API_PATH}/persona`,
      method: "post",
      data: body,
    });
  },

  /** 修改人格预设 */
  updatePersona(id: number, body: { name?: string; prompt?: string }) {
    return request<ApiResponse>({
      url: `${API_PATH}/persona/${id}`,
      method: "put",
      data: body,
    });
  },

  /** 启用人格预设 */
  activatePersona(id: number) {
    return request<ApiResponse>({
      url: `${API_PATH}/persona/${id}/activate`,
      method: "put",
    });
  },

  /** 删除人格预设 */
  deletePersona(id: number) {
    return request<ApiResponse>({
      url: `${API_PATH}/persona/${id}`,
      method: "delete",
    });
  },
};

export default BotAPI;
