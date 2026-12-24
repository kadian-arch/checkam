// Light or dark, one setting for the whole of CheckAm: the public site and the workspace read and write the same choice.
// CheckAm opens dark; a person who switches keeps their choice on that device.
import { useEffect, useState } from "react";

export type Theme = "light" | "dark";
const KEY = "checkam.theme";

export function savedTheme(): Theme | null {
  try {
    const saved = localStorage.getItem(KEY);
    return saved === "light" || saved === "dark" ? saved : null;
  } catch { return null; }
}

export function pickTheme(): Theme {
  return savedTheme() ?? "dark";
}

// set before the first paint, so a page never flashes in the other theme while it loads
if (typeof document !== "undefined") document.documentElement.dataset.theme = pickTheme();

export function useTheme(): [Theme, () => void] {
  const [theme, setTheme] = useState<Theme>(pickTheme);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    // the phone status bar takes the page colour too
    document.querySelectorAll("meta[name=theme-color]").forEach((m) => m.setAttribute("content", theme === "light" ? "#f5f3ee" : "#090d14"));
  }, [theme]);
  const toggle = () => {
    const next: Theme = theme === "light" ? "dark" : "light";
    try { localStorage.setItem(KEY, next); } catch { /* private browsing: the choice lasts this visit */ }
    setTheme(next);
  };
  return [theme, toggle];
}
