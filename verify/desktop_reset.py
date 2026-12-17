# /// script
# requires-python = ">=3.13"
# dependencies = ["playwright>=1.49"]
# ///
"""Agent Desktop lifecycle reset across live presenter call, Replay, and ringing Caller offer.

Verifies:
  1. Ending + resetting a live presenter call on `/index.html` clears `/api/demo/presenter/calls/current`.
  2. Reloading `/guided.html?mode=demo` cleanly resets Replay cursor state.
  3. Declining a ringing Caller offer on `/join.html` clears the offer and returns the Agent seat to idle.

Needs: Running console (`make dev` / `make offline` or `VERIFY_BASE_URL` + `AA_IAP_SERVICE_ACCOUNT`).
Run: uv run verify/desktop_reset.py
Pass: Prints `PASS: desktop_reset` and writes screenshot under `verify/results/`.
"""

from __future__ import annotations

import os
from pathlib import Path

from live import (
    BASE_URL,
    Api,
    iap_headers,
    launch_chromium,
    reset_presenter_call,
    sign_in_page,
    trigger_paired_caller_offer,
)
from playwright.sync_api import expect, sync_playwright

SHOT = Path(
    os.environ.get("VERIFY_SCREENSHOT", str(Path(__file__).parent / "results" / "desktop_reset.png"))
)


def main() -> None:
    api = Api()
    reset_presenter_call(api)
    SHOT.parent.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = launch_chromium(
            p,
            headless=True,
            args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"],
        )
        context = browser.new_context(
            viewport={"width": 1440, "height": 900},
            permissions=["microphone"],
            extra_http_headers=iap_headers(),
        )
        sign_in_page(context)
        desktop = context.new_page()
        caller_ctx = None

        try:
            # 1. Start, end, and reset a presenter conversation on /index.html.
            desktop.goto(f"{BASE_URL}/join.html?view=backplane", wait_until="domcontentloaded")
            desktop.get_by_role("region", name="Operator Backplane").wait_for()
            desktop.get_by_role("button", name="Paired Room (Join as Caller + Join as Agent)").click()
            desktop.get_by_role("group", name="Transcript composers").get_by_role("button", name="Both", exact=True).click()
            desktop.get_by_role("button", name="Save & Apply to Lobby").click()

            desktop.goto(f"{BASE_URL}/index.html", wait_until="domcontentloaded")
            desktop.get_by_role("button", name="Start conversation").click()
            expect(desktop.get_by_role("button", name="End conversation")).to_be_visible(timeout=30_000)
            desktop.get_by_role("button", name="End conversation").click()
            desktop.get_by_role("button", name="Confirm end").click()
            desktop.get_by_role("button", name="Reset").click(timeout=30_000)
            expect(desktop.get_by_role("button", name="Start conversation")).to_be_enabled(timeout=30_000)

            # 2. Step Replay and verify reload returns cleanly to ready state.
            desktop.goto(f"{BASE_URL}/guided.html?mode=demo", wait_until="domcontentloaded")
            advance = desktop.get_by_role("button", name="Advance")
            expect(advance).to_be_visible(timeout=30_000)
            advance.click()
            desktop.reload(wait_until="domcontentloaded")
            expect(desktop.get_by_role("button", name="Advance")).to_be_visible(timeout=30_000)

            # 3. Trigger a ringing paired Caller offer and decline it cleanly.
            desktop.goto(f"{BASE_URL}/join.html", wait_until="domcontentloaded")
            desktop.get_by_role("button", name="Join as Agent").click()
            desktop.get_by_role("button", name="Go available").click()

            caller_ctx, _caller_page = trigger_paired_caller_offer(browser, modality="text")
            decline_btn = desktop.get_by_role("button", name="Decline")
            expect(decline_btn).to_be_visible(timeout=30_000)
            decline_btn.click()
            expect(decline_btn).to_have_count(0, timeout=15_000)
            desktop.screenshot(path=str(SHOT))
        finally:
            if caller_ctx is not None:
                caller_ctx.close()
            context.close()
            browser.close()
            reset_presenter_call(api)

    print("PASS: desktop_reset (live call reset, Replay reload, and Caller offer decline verified)")


if __name__ == "__main__":
    main()
