import { initializeConsoleTheme } from "../../cockpit/chrome/ConsoleTheme";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import "../../styles/app.css";
import { CatalogApp } from "./CatalogApp";

initializeConsoleTheme();
const root = document.getElementById("root");
if (!root) {
  throw new Error("catalog.html must provide a #root element");
}

createRoot(root).render(
  <StrictMode>
    <CatalogApp />
  </StrictMode>,
);
