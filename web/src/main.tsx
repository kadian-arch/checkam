import React from "react";
import { createRoot } from "react-dom/client";
import { prepareSeal } from "./sealed";
import App from "./App";
import "./styles.css";

prepareSeal();
createRoot(document.getElementById("root")!).render(<React.StrictMode><App /></React.StrictMode>);

// the offline shell only on the real site: local runs over plain http stay simple to debug
if ("serviceWorker" in navigator && location.protocol === "https:") {
  window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js").catch(() => {}));
}
