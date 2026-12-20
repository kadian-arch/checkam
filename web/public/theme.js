// Runs before the page draws, so a dark-mode phone never flashes white. Same rule as the app: the person's
// own choice first, then the phone's setting. The analyst desk is always dark.
(function () {
  var t = null;
  try { t = localStorage.getItem("checkam.theme"); } catch (e) {}
  if (location.pathname.indexOf("/analyst") === 0) t = "dark";
  if (t !== "light" && t !== "dark") t = window.matchMedia && matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  document.documentElement.setAttribute("data-theme", t);
  // the plain text kept for search engines stays hidden while the page starts, and comes back if the page script never arrives
  document.documentElement.setAttribute("data-js", "");
  setTimeout(function () { if (document.getElementById("static")) document.documentElement.removeAttribute("data-js"); }, 12000);
  // the right language for screen readers before the page script runs
  try {
    var l = localStorage.getItem("checkam.lang") || (navigator.language || "en").slice(0, 2);
    if (l === "fr" || l === "en") document.documentElement.setAttribute("lang", l);
    // the tab shows the reader's language from the first instant; the page then sets its own title
    if (l === "fr" && location.pathname.indexOf("/analyst") !== 0) document.title = "CheckAm : l'intelligence antifraude du Cameroun";
    if (l === "fr" && location.pathname.indexOf("/analyst") === 0) document.title = "CheckAm Intel : espace de travail";
  } catch (e) {}
  // Lite (low-data) mode, same rule as src/lite.ts: the person's choice, else Data Saver or a 2G link.
  // In Lite the web fonts are never requested and the page uses the phone's own fonts.
  var lite = null;
  try { var s = localStorage.getItem("checkam.lite"); lite = s === "1" ? true : s === "0" ? false : null; } catch (e) {}
  if (lite === null) {
    var c = navigator.connection;
    lite = !!c && (c.saveData === true || c.effectiveType === "slow-2g" || c.effectiveType === "2g");
  }
  if (lite) { document.documentElement.setAttribute("data-lite", ""); return; }
  var head = document.head;
  ["https://fonts.googleapis.com", "https://fonts.gstatic.com"].forEach(function (h) {
    var p = document.createElement("link");
    p.rel = "preconnect";
    p.href = h;
    if (h.indexOf("gstatic") > 0) p.crossOrigin = "";
    head.appendChild(p);
  });
  var f = document.createElement("link");
  f.rel = "stylesheet";
  f.href = "https://fonts.googleapis.com/css2?family=Atkinson+Hyperlegible:wght@400;700&family=Fraunces:opsz,wght,SOFT,WONK@9..144,400..700,0..100,0..1&family=JetBrains+Mono:wght@400;500;600&display=swap";
  f.setAttribute("data-fonts", "");
  head.appendChild(f);
})();
