import { initializeConsoleTheme } from "../../cockpit/chrome/ConsoleTheme";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import "../../styles/app.css";
import { RoomPreview } from "./RoomPreview";

initializeConsoleTheme();
const root = document.getElementById("root");
if (!root) throw new Error("join.html must provide a #root element");

createRoot(root).render(
  <StrictMode>
    <main className="min-h-dvh bg-muted text-foreground">
      <h1 className="sr-only">Agent Assist demo waiting room</h1>
      <RoomPreview mode="live" />
    </main>
  </StrictMode>,
);
