import { initializeConsoleTheme } from "./cockpit/chrome/ConsoleTheme";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import "./styles/app.css";
import { ConsoleApp } from "./hosts/console/ConsoleApp";

initializeConsoleTheme();
const root = document.getElementById("root");
if (!root) {
  throw new Error("index.html must provide a #root element");
}

createRoot(root).render(
  <StrictMode>
    <ConsoleApp />
  </StrictMode>,
);
