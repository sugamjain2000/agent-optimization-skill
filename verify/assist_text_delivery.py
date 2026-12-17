# /// script
# requires-python = ">=3.13"
# dependencies = ["playwright>=1.49"]
# ///
"""Live text delivery & Google UI Modules proactive guidance verification.

Verifies on `/index.html` (with UIM surface enabled via Operator Backplane):
  1. Before `Start conversation`, the `Caller message` and `Agent message`
     composers remain disabled and accept no input.
  2. Once the live conversation becomes active, `<agent-assist-companion-agent>`
     mounts and submitting a Cymbal Health inquiry via `Send as Caller` delivers
     the turn to Dialogflow and renders a live Companion proactive guidance card.
  3. Ending and resetting the call leaves no dangling active session.

Needs: Running console (`make dev` or `VERIFY_BASE_URL` + `AA_IAP_SERVICE_ACCOUNT`)
       bound to a live Cymbal Health Companion profile.
Run: uv run verify/assist_text_delivery.py
Pass: Prints `PASS: assist_text_delivery` and writes screenshot under `verify/results/`.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from live import (
    BASE_URL,
    Api,
    iap_headers,
    launch_chromium,
    reset_presenter_call,
    sign_in_page,
)
from playwright.sync_api import expect, sync_playwright

MESSAGE = "Hi, my member ID is CYM-100001. Why was the prior authorization for my medication denied?"
SHOT = Path(
    os.environ.get("VERIFY_SCREENSHOT", str(Path(__file__).parent / "results" / "assist_text_delivery.png"))
)


def configure_solo_uim_chat(page) -> None:
    """Ensure Backplane is set to Solo Presenter + Google UI Modules + Both composers."""
    page.goto(f"{BASE_URL}/join.html?view=backplane", wait_until="domcontentloaded")
    page.get_by_role("region", name="Operator Backplane").wait_for()
    page.get_by_role("button", name="Solo Presenter (Single Browser / Both Roles)").click()
    page.get_by_role("button", name="Google UI Modules (gstatic web components)").click()
    page.get_by_role("group", name="Transcript composers").get_by_role("button", name="Both", exact=True).click()
    page.get_by_role("button", name="Save & Apply to Lobby").click()


def wait_for_uim_guidance(panel, timeout_s: float = 90.0) -> str:
    """Wait until `<agent-assist-companion-agent>` renders non-empty proactive guidance."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        cards = panel.locator(
            "companion-agent-next-best-action-container, companion-agent-active-workflow"
        )
        if cards.count() > 0 and cards.first.is_visible():
            text = cards.first.inner_text().strip()
            if text:
                return text.splitlines()[0]
        time.sleep(1.0)
    raise AssertionError(f"No Companion guidance rendered in UIM panel within {timeout_s:.0f}s")


def main() -> None:
    api = Api()
    reset_presenter_call(api)
    SHOT.parent.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = launch_chromium(p, headless=True)
        context = browser.new_context(
            viewport={"width": 1440, "height": 960},
            extra_http_headers=iap_headers(),
        )
        sign_in_page(context)
        desktop = context.new_page()

        try:
            configure_solo_uim_chat(desktop)
            desktop.goto(f"{BASE_URL}/index.html", wait_until="domcontentloaded")
            desktop.get_by_role("heading", name="Agent Assist Demo Console").wait_for()

            caller_box = desktop.get_by_label("Caller message")
            agent_box = desktop.get_by_label("Agent message")
            expect(caller_box).to_be_disabled()
            expect(agent_box).to_be_disabled()

            desktop.get_by_role("button", name="Start conversation").click()
            expect(caller_box).to_be_enabled(timeout=60_000)
            panel = desktop.locator("agent-assist-companion-agent")
            expect(panel).to_have_count(1, timeout=30_000)

            caller_box.fill(MESSAGE)
            desktop.get_by_role("button", name="Send as Caller").click()

            title = wait_for_uim_guidance(panel)
            desktop.screenshot(path=str(SHOT))

            desktop.get_by_role("button", name="End conversation").click()
            desktop.get_by_role("button", name="Confirm end").click()
            desktop.get_by_role("button", name="Reset").click(timeout=30_000)
        finally:
            browser.close()
            reset_presenter_call(api)

    print(f"PASS: assist_text_delivery (rendered UIM guidance: {title!r})")


if __name__ == "__main__":
    main()
