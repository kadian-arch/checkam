// Low-data mode ("Lite"): system fonts, no decoration, nothing optional fetched early. The person's own choice wins;
// without one it follows the phone (Data Saver on, or a 2G connection). public/theme.js applies the same rule before
// the page draws, so the web fonts are never requested in Lite.

const KEY = "checkam.lite";
const FONTS = "https://fonts.googleapis.com/css2?family=Atkinson+Hyperlegible:wght@400;700&family=Fraunces:opsz,wght,SOFT,WONK@9..144,400..700,0..100,0..1&family=JetBrains+Mono:wght@400;500;600&display=swap";

type Conn = { saveData?: boolean; effectiveType?: string; addEventListener?: (t: string, f: () => void) => void; removeEventListener?: (t: string, f: () => void) => void };
export const connection = (): Conn | undefined => (typeof navigator === "undefined" ? undefined : (navigator as unknown as { connection?: Conn }).connection);

export function slowLink(): boolean {
  const c = connection();
  return !!c && (c.saveData === true || c.effectiveType === "slow-2g" || c.effectiveType === "2g");
}

export function savedLite(): boolean | null {
  try {
    const v = localStorage.getItem(KEY);
    return v === "1" ? true : v === "0" ? false : null;
  } catch { return null; }
}

export const pickLite = (): boolean => savedLite() ?? slowLink();

export function saveLite(on: boolean) {
  try { localStorage.setItem(KEY, on ? "1" : "0"); } catch {}
}

// other parts of the page ask this before loading anything optional (media, prefetches)
export const isLite = (): boolean => typeof document !== "undefined" && document.documentElement.hasAttribute("data-lite");

export function applyLite(on: boolean) {
  const root = document.documentElement;
  if (on) root.setAttribute("data-lite", "");
  else {
    root.removeAttribute("data-lite");
    // leaving Lite brings the brand fonts back; theme.js left them out when the page opened in Lite
    if (!document.querySelector("link[data-fonts]")) {
      const l = document.createElement("link");
      l.rel = "stylesheet";
      l.href = FONTS;
      l.dataset.fonts = "";
      document.head.appendChild(l);
    }
  }
}
