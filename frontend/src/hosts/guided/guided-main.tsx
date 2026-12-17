import { initializeConsoleTheme } from "../../cockpit/chrome/ConsoleTheme";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import "../../styles/app.css";
import { GuidedAgentApp } from "./GuidedAgentApp";

initializeConsoleTheme();
const root = document.getElementById("root");
if (!root) throw new Error("guided.html must provide a #root element");
const initialMode = new URLSearchParams(window.location.search).get("mode") === "demo" ? "demo" : "live";
createRoot(root).render(<StrictMode><GuidedAgentApp initialMode={initialMode} /></StrictMode>);
