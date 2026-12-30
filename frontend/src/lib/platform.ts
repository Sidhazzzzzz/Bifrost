export function isMacPlatform(): boolean {
  if (typeof navigator === "undefined") {
    return false;
  }
  const uaDataPlatform = (navigator as Navigator & { userAgentData?: { platform?: string } })
    .userAgentData?.platform;
  const platform = uaDataPlatform || navigator.platform || navigator.userAgent || "";
  return /mac|iphone|ipad|ipod/i.test(platform);
}

export function isTouchDevice(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return false;
  }
  return window.matchMedia("(pointer: coarse)").matches;
}

export function getModifierKey(): string {
  return isMacPlatform() ? "⌘" : "Ctrl";
}

export function formatShortcut(key: string): string {
  const mod = getModifierKey();
  return isMacPlatform() ? `${mod}${key}` : `${mod} ${key}`;
}
