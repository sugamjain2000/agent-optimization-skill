import { initializeConsoleTheme } from "../../cockpit/chrome/ConsoleTheme";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import "../../styles/app.css";
import { DemoPortalApp } from "./DemoPortalApp";

initializeConsoleTheme();
const root = document.getElementById("root");
if (!root) {
  throw new Error("demo.html must provide a #root element");
}

createRoot(root).render(
  <StrictMode>
    <DemoPortalApp />
  </StrictMode>,
);
