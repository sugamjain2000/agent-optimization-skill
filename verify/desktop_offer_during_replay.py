# /// script
# requires-python = ">=3.13"
# dependencies = ["playwright>=1.49"]
# ///
"""Paired Caller offer handover after guided Replay rehearsal.

Verifies that an operator rehearsing Replay (`/guided.html?mode=demo`) can step
through a recorded turn and immediately transition to the Paired Room Agent seat
(`/join.html`), receive a live Caller incoming offer, accept it (`Accept call`),
and land in an isolated two-browser live session (`Agent message` visible, zero
`Caller message` leakage on the Agent seat).

Needs: Running console (`make dev` / `make offline` or `VERIFY_BASE_URL` + `AA_IAP_SERVICE_ACCOUNT`).
Run: uv run verify/desktop_offer_during_replay.py
Pass: Prints `PASS: desktop_offer_during_replay` and writes screenshot under `verify/results/`.
"""

from __future__ import annotations

import os
from pathlib import Path

from live import (
    BASE_URL,
    iap_headers,
    launch_chromium,
    sign_in_page,
    trigger_paired_caller_offer,
)
from playwright.sync_api import expect, sync_playwright

SHOT = Path(
    os.environ.get(
        "VERIFY_SCREENSHOT",
        str(Path(__file__).parent / "results" / "desktop_offer_during_replay.png"),
    )
)


def main() -> None:
    SHOT.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = launch_chromium(
            p,
            headless=True,
            args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"],
        )
        agent_ctx = browser.new_context(
            viewport={"width": 1440, "height": 900},
            permissions=["microphone"],
            extra_http_headers=iap_headers(),
        )
        sign_in_page(agent_ctx)
        desktop = agent_ctx.new_page()
        caller_ctx = None

        try:
            desktop.goto(f"{BASE_URL}/join.html?view=backplane", wait_until="domcontentloaded")
            desktop.get_by_role("region", name="Operator Backplane").wait_for()
            desktop.get_by_role("button", name="Paired Room (Join as Caller + Join as Agent)").click()
            desktop.get_by_role("button", name="Save & Apply to Lobby").click()

            # 1. Step through guided Replay rehearsal first.
            desktop.goto(f"{BASE_URL}/guided.html?mode=demo", wait_until="domcontentloaded")
            advance = desktop.get_by_role("button", name="Advance")
            expect(advance).to_be_visible(timeout=30_000)
            advance.click()

            # 2. Take the Agent seat and receive a live Caller offer.
            desktop.goto(f"{BASE_URL}/join.html", wait_until="domcontentloaded")
            desktop.get_by_role("button", name="Join as Agent").click()
            desktop.get_by_role("button", name="Go available").click()

            caller_ctx, _caller_page = trigger_paired_caller_offer(browser, modality="text")
            accept_btn = desktop.get_by_role("button", name="Accept call")
            expect(accept_btn).to_be_visible(timeout=30_000)
            accept_btn.click()

            expect(desktop.get_by_label("Agent message")).to_be_visible(timeout=30_000)
            expect(desktop.get_by_label("Caller message")).to_have_count(0)
            desktop.screenshot(path=str(SHOT))

            end_btn = desktop.get_by_role("button", name="End conversation")
            if end_btn.count() > 0 and end_btn.is_visible():
                end_btn.click()
                confirm_btn = desktop.get_by_role("button", name="Confirm end")
                if confirm_btn.count() > 0:
                    confirm_btn.click()
        finally:
            if caller_ctx is not None:
                caller_ctx.close()
            agent_ctx.close()
            browser.close()

    print("PASS: desktop_offer_during_replay (Replay rehearsal -> live Caller offer accepted cleanly)")


if __name__ == "__main__":
    main()
