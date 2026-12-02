import { request } from "@utils";

const base = "/qqbot/steam";

export type SteamPushKind = "giveaway" | "epic_giveaway" | "group_lows";

export interface SteamGroup {
  group_id: number;
  group_name: string;
  subscriptions: Record<SteamPushKind, boolean>;
}

export interface SteamSchedule {
  interval_minutes: number;
  quiet_start: number;
  quiet_end: number;
}

export interface SteamScheduleSettings {
  current: SteamSchedule;
  defaults: SteamSchedule;
}

interface SteamPushResult {
  sent?: number;
  failed?: number;
  skipped?: string;
}

export const SteamAPI = {
  groupSubscriptions: () =>
    request<ApiResponse<SteamGroup[]>>({ url: base + "/group-subscriptions", method: "get" }),
  setGroupSubscription: (groupId: number, kind: SteamPushKind, enabled: boolean) =>
    request<ApiResponse>({
      url: base + "/group-subscriptions/" + groupId + "/" + kind,
      method: "put",
      data: { enabled },
      timeout: 120000,
    }),
  setAllGroupSubscriptions: (enabled: boolean, kind?: SteamPushKind) =>
    request<ApiResponse<SteamGroup[]>>({
      url: base + "/group-subscriptions" + (kind === undefined ? "" : "/" + kind),
      method: "put",
      data: { enabled },
      timeout: 120000,
    }),
  schedule: () =>
    request<ApiResponse<SteamScheduleSettings>>({ url: base + "/schedule", method: "get" }),
  saveSchedule: (data: SteamSchedule) =>
    request<ApiResponse>({ url: base + "/schedule", method: "put", data }),
  pushNow: (kinds: SteamPushKind[], groupIds: number[]) =>
    request<ApiResponse<SteamPushResult>>({
      url: base + "/push-now",
      method: "post",
      data: { kinds, group_ids: groupIds },
      timeout: 120000,
    }),
};
