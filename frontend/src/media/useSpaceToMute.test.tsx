import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import { HOLD_TO_TALK_MS, useSpaceToMute, type KeyRoute } from "./useSpaceToMute";

function Harness({ initialRoute = "caller" as KeyRoute, enabled = true }: { initialRoute?: KeyRoute; enabled?: boolean }) {
  const [route, setRoute] = useState<KeyRoute>(initialRoute);
  const [clock, setClock] = useState(1000);
  useSpaceToMute({ enabled, route, select: setRoute, now: () => clock });
  return (
    <div>
      <span data-testid="route">{route ?? "muted"}</span>
      <button type="button" onClick={() => setClock((t) => t + HOLD_TO_TALK_MS + 50)}>
        Advance clock
      </button>
      <input aria-label="Notes" type="text" />
    </div>
  );
}

describe("useSpaceToMute", () => {
  it("switches roles with ArrowLeft/ArrowRight and toggles mute on Space tap vs Push-to-Talk hold", () => {
    render(<Harness initialRoute="caller" />);
    expect(screen.getByTestId("route")).toHaveTextContent("caller");

    // Tap Space -> mutes
    fireEvent.keyDown(window, { key: " " });
    fireEvent.keyUp(window, { key: " " });
    expect(screen.getByTestId("route")).toHaveTextContent("muted");

    // Hold Space >= 275ms while muted -> unmutes during hold, re-mutes on release
    fireEvent.keyDown(window, { key: " " });
    expect(screen.getByTestId("route")).toHaveTextContent("caller");
    fireEvent.click(screen.getByRole("button", { name: "Advance clock" }));
    fireEvent.keyUp(window, { key: " " });
    expect(screen.getByTestId("route")).toHaveTextContent("muted");

    // ArrowRight -> switches to agent
    fireEvent.keyDown(window, { key: "ArrowRight" });
    expect(screen.getByTestId("route")).toHaveTextContent("agent");

    // Editable text input ignores Space so typing works normally
    const input = screen.getByLabelText("Notes");
    input.focus();
    fireEvent.keyDown(input, { key: " " });
    expect(screen.getByTestId("route")).toHaveTextContent("agent");
  });
});
