import { initializeConsoleTheme } from "../../cockpit/chrome/ConsoleTheme";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "../../styles/app.css";
import { ReplayApp } from "./ReplayApp";

initializeConsoleTheme();
const root = document.getElementById("root");
if (!root) throw new Error("replay.html must provide a #root element");
createRoot(root).render(<StrictMode><ReplayApp /></StrictMode>);
