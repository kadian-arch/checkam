// Test mode for the team: open the site once with ?test=on and the checks of this phone or computer are answered as usual and left out of
// the public figures. ?test=off ends it. The server side is api/checkam/testers.py.
const KEY = "checkam.test";

try {
  const ask = new URLSearchParams(location.search).get("test");
  if (ask === "on") localStorage.setItem(KEY, "1");
  if (ask === "off") localStorage.removeItem(KEY);
} catch {}

export function testing(): boolean {
  try { return localStorage.getItem(KEY) === "1"; } catch { return false; }
}

export const testHeader = (): Record<string, string> => (testing() ? { "X-CheckAm-Test": "1" } : {});
