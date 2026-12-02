import { request } from "@utils";

export interface PetpetTemplate {
  key: string;
  aliases: string[];
  type: string;
  avatar_count: number;
  meaning: string;
  usage: string;
  tags: string[];
  avatar_roles: string[];
  avatar_rule: string;
  default_texts: string[];
}

export interface PetpetResult {
  template: string;
  data_url: string;
  filename: string;
}

export interface PetpetEditorFrame {
  image: string;
  box: [number, number, number, number];
  boxes?: [number, number, number, number][];
}

export interface PetpetEditorSlot {
  role: "FROM" | "TO";
  round: boolean;
  on_top: boolean;
  fit: string;
  angle: number;
}

export interface PetpetDraft {
  key: string;
  aliases: string[];
  frames: PetpetEditorFrame[];
  delay: number;
  round: boolean;
  on_top: boolean;
  fit: string;
  angle: number;
  in_random: boolean;
  avatar?: string;
  from_avatar?: string;
  slots?: PetpetEditorSlot[];
}

export const PetpetAPI = {
  rename: (data: { template: string; key: string; aliases: string[] }) =>
    request<ApiResponse>({ url: "/qqbot/petpet/rename", method: "post", data }),
  avatar: (qq: string) =>
    request<ApiResponse<{ data_url: string; filename: string }>>({
      url: "/qqbot/petpet/avatar",
      method: "get",
      params: { qq },
      timeout: 90000,
    }),
  split: (data: FormData) =>
    request<
      ApiResponse<{
        frames: PetpetEditorFrame[];
        width: number;
        height: number;
        delay: number;
        delays: number[];
      }>
    >({ url: "/qqbot/petpet/editor/split", method: "post", data, timeout: 120000 }),
  previewDraft: (data: PetpetDraft) =>
    request<ApiResponse<PetpetResult>>({
      url: "/qqbot/petpet/editor/preview",
      method: "post",
      data,
      timeout: 120000,
    }),
  saveDraft: (data: PetpetDraft) =>
    request<ApiResponse>({
      url: "/qqbot/petpet/editor/save",
      method: "post",
      data,
      timeout: 120000,
    }),
  saveMeaning: (data: { template: string; meaning: string; usage: string; tags: string[] }) =>
    request<ApiResponse>({ url: "/qqbot/petpet/meaning", method: "post", data }),
  templates: () =>
    request<ApiResponse<{ templates: PetpetTemplate[]; avatars: { from: string; to: string } }>>({
      url: "/qqbot/petpet/templates",
      method: "get",
    }),
  render: (data: FormData) =>
    request<ApiResponse<PetpetResult>>({
      url: "/qqbot/petpet/render",
      method: "post",
      data,
      timeout: 120000,
    }),
};
