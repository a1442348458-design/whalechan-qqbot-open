import { request } from "@utils";

export interface BroadcastJob {
  id: string;
  state: "running" | "completed" | "cancelled";
  text: string;
  image_count: number;
  total: number;
  completed: number;
  success: number;
  failed: number;
  results: { group_id: number; group_name: string; state: string; error: string }[];
}

export default {
  status() {
    return request<ApiResponse<BroadcastJob | null>>({
      url: "/qqbot/broadcast/status",
      method: "get",
    });
  },
  start(data: { text: string; group_ids: number[]; interval: number; images?: File[] }) {
    const { images = [], ...body } = data;
    if (images.length) {
      const form = new FormData();
      form.append("text", body.text);
      form.append("interval", String(body.interval));
      body.group_ids.forEach((id) => form.append("group_ids", String(id)));
      images.forEach((image) => form.append("images", image));
      return request<ApiResponse<BroadcastJob>>({
        url: "/qqbot/broadcast/start-with-images",
        method: "post",
        data: form,
        headers: { "Content-Type": "multipart/form-data" },
        timeout: 120000,
      });
    }
    return request<ApiResponse<BroadcastJob>>({
      url: "/qqbot/broadcast/start",
      method: "post",
      data: body,
    });
  },
  cancel() {
    return request<ApiResponse<BroadcastJob>>({ url: "/qqbot/broadcast/cancel", method: "post" });
  },
};
