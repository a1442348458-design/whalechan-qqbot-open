import whaleAvatar from "@imgs/common/whale-chan-icon.png";

export function resolveBrandAvatar(avatar?: string | null): string {
  const value = avatar?.trim();
  return value || whaleAvatar;
}
