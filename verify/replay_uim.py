# /// script
# requires-python = ">=3.13"
# dependencies = ["playwright>=1.49", "companion-replay"]
# [tool.uv.sources]
# companion-replay = { path = "../middleware/replay" }
# ///
"""Replay a compiled tape through the notifier and the real Google module.

Verifies: the standalone replay host mounts ``<agent-assist-companion-agent>``
inside the cockpit's assist column — CRM/customer left, transcript centre,
guided transport bottom-left — against the replay runtime's Socket.IO
handshake with the minted token, room join, verbatim provider-shaped
envelopes. Transcript delivery is asserted at the connector's DOM boundary
(``new-message-received`` on the bundle's ``_uiModuleEventTarget``) and in the
React transcript panel: one cursor drives both, so advancing the guided
transport seeks the tape and a playing tape advances the transcript
checkpoint-by-checkpoint. Guidance and tool cards render in the real module
DOM; a scripted private ask returns its authored answer through the local
proxy's ``analyzeContent``; Back seeks rewind (remount, re-delivered prefix);
Restart returns to the opening boundary. The replay surface is identified
inside Call controls ("Replay playback"); there is no in-app renderer
switch — the React cockpit is a separate ``gecx:companion-ui`` surface.
Why: the socket lifecycle, remount ordering and the Google module's DOM exist
only in a browser; unit tests stub that boundary.
Needs: ``npm --prefix frontend run build:replay`` output at
``frontend/dist-replay/``; Playwright's chromium
(``uv run --with playwright playwright install chromium``); network access to
the Google UI Modules CDN (www.gstatic.com). No cloud credentials — the
replay runtime serves every provider call locally.
Run: uv run verify/replay_uim.py
Pass: exits 0; report under verify/results/replay_uim/.
"""

import asyncio
import socket
import threading
import time
import urllib.request
from pathlib import Path

import uvicorn
from playwright.async_api import async_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "frontend/dist-replay"
LIBRARY = ROOT / "demo-build/demo-example/03-build/companion-replay/replay-library.json"


def free_port() -> int:
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    return port


def serve() -> tuple[uvicorn.Server, threading.Thread, int]:
    from companion_replay.app import create_app
    from companion_replay.package import ReplayConfig

    app = create_app(
        ReplayConfig(
            library=LIBRARY,
            contract_root=ROOT / "middleware/gateway/src",
            catalog=ROOT / "middleware/replay/recording-shapes/catalog.json",
            static_dir=STATIC,
        )
    )
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(300):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/readyz", timeout=0.5)
            return server, thread, port
        except Exception:
            time.sleep(0.1)
    raise RuntimeError("replay service did not become ready")


async def open_options(page) -> None:
    """Open the transport's Options popover (a <details> in the call panel)."""
    details = page.locator("details", has=page.locator("summary", has_text="Options"))
    if await details.count() and not await details.first.evaluate("el => el.open"):
        await details.first.locator("summary").click()
        # The popover anchors to the bottom-left controls; a right-anchored
        # panel grows off the left edge of the viewport.
        popover = details.first.locator("> div")
        box = await popover.bounding_box()
        assert box is not None and box["x"] >= 0, f"Options popover renders off-viewport: {box}"


async def main() -> None:
    if not (STATIC / "replay.html").is_file():
        raise SystemExit("frontend/dist-replay/replay.html missing — run npm --prefix frontend run build:replay")
    out = Path("verify/results/replay_uim")
    out.mkdir(parents=True, exist_ok=True)
    server, thread, port = serve()
    origin = f"http://127.0.0.1:{port}"
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            page = await browser.new_page(viewport={"width": 1500, "height": 1000})
            errors: list[str] = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            await page.goto(origin + "/")

            # The stamped flags mount the real module; the call-controls
            # transport is the only replay identification on the surface.
            await expect(page.get_by_test_id("replay-playback")).to_be_visible()
            module = page.locator("agent-assist-companion-agent")
            await expect(module).to_be_visible(timeout=30_000)
            composer = page.get_by_placeholder("Say something to your assistant")
            await expect(composer).to_be_visible(timeout=30_000)
            await expect(page.get_by_text("Opening context", exact=True)).to_be_visible(timeout=15_000)

            # The cockpit frame stays: CRM left, transcript centre, and the
            # module sits in the right (assist) column, not the whole stage.
            await expect(page.get_by_test_id("assist-panel")).to_be_visible()
            await expect(page.get_by_test_id("transcript")).to_be_visible()
            await expect(page.get_by_test_id("call-controls")).to_be_visible()
            box = await module.bounding_box()
            assert box is not None, "module has no layout box"
            assert box["x"] > 700, f"module is not in the right column: {box}"
            await expect(page.get_by_text("Riley Okafor", exact=True)).to_be_visible()
            await page.screenshot(path=str(out / "mounted.png"), full_page=True)

            # Count transcript envelopes at the connector's DOM boundary: the
            # bundle translates socket `new-message-event` frames into
            # `new-message-received` CustomEvents on _uiModuleEventTarget, the
            # detached target common.js creates during bootstrap.
            await page.evaluate(
                """() => {
                    window.__msgs = [];
                    const hook = () => {
                        const t = window._uiModuleEventTarget;
                        if (!t) { setTimeout(hook, 50); return; }
                        if (t.__hooked) return;
                        t.__hooked = true;
                        t.addEventListener('new-message-received', e => {
                            window.__msgs.push(e.detail && e.detail.participantRole);
                        });
                    };
                    hook();
                }"""
            )

            # Play: caller turns ride the notifier through the real connector,
            # the authored guidance card renders in the module DOM, and the
            # shared cursor advances the React transcript checkpoint by
            # checkpoint — the caller's first line lands in the centre panel.
            await open_options(page)
            await page.get_by_role("button", name="Play tape", exact=True).click()
            await page.wait_for_function(
                "() => (window.__msgs || []).filter(r => r === 'END_USER').length >= 2",
                timeout=30_000,
            )
            await expect(
                page.get_by_text("I can help with the benefits consultation", exact=False).first
            ).to_be_visible(timeout=30_000)
            await expect(
                page.get_by_text("I need to move my benefits consultation", exact=False).first
            ).to_be_visible(timeout=30_000)
            await open_options(page)
            await page.get_by_role("button", name="Pause tape", exact=True).click()
            roles = await page.evaluate("() => window.__msgs")
            assert "END_USER" in roles, f"caller turns never reached the connector: {roles}"
            await page.screenshot(path=str(out / "playing.png"), full_page=True)

            # A scripted private ask answers through the proxy's reply table —
            # the pack's authored ask, matched case-insensitively by substring.
            await composer.fill(
                "Does the benefits consultation require uploaded documents, "
                "and what should the member prepare?"
            )
            await composer.press("Enter")
            await expect(
                page.get_by_text("no uploaded documents", exact=False).first
            ).to_be_visible(timeout=30_000)
            await page.screenshot(path=str(out / "reactive-answer.png"), full_page=True)

            # Advance to the tool gate beat (beat 10 authors
            # NEEDS_CONFIRMATION): one guided step drives the checkpoint fold
            # and seeks the tape together.
            for _ in range(14):
                if await page.get_by_text("Move benefits consultation", exact=False).count():
                    break
                await page.get_by_role("button", name="Advance", exact=True).click()
                await page.wait_for_timeout(400)
            await expect(
                page.get_by_text("Move benefits consultation", exact=False).first
            ).to_be_visible(timeout=15_000)
            await page.screenshot(path=str(out / "gate.png"), full_page=True)

            # Back seeks rewind the tape: the module remounts and re-delivers
            # only the surviving prefix, so the gate card must be gone.
            for _ in range(6):
                await page.get_by_role("button", name="Back", exact=True).click()
                await page.wait_for_timeout(600)
                if await page.get_by_text("Move benefits consultation", exact=False).count() == 0:
                    break
            await expect(module).to_be_visible(timeout=30_000)
            await expect(
                page.get_by_text("Move benefits consultation", exact=False)
            ).to_have_count(0, timeout=15_000)
            await page.screenshot(path=str(out / "rewound.png"), full_page=True)

            # Forward again re-delivers the gate; Restart returns both sides
            # to the opening boundary.
            for _ in range(14):
                if await page.get_by_text("Move benefits consultation", exact=False).count():
                    break
                await page.get_by_role("button", name="Advance", exact=True).click()
                await page.wait_for_timeout(400)
            await expect(
                page.get_by_text("Move benefits consultation", exact=False).first
            ).to_be_visible(timeout=15_000)
            await open_options(page)
            await page.get_by_role("button", name="Restart", exact=True).click()
            await expect(page.get_by_text("Opening context", exact=True)).to_be_visible(timeout=15_000)
            await expect(module).to_be_visible(timeout=30_000)
            await page.screenshot(path=str(out / "restarted.png"), full_page=True)

            # No in-app renderer switch: the React cockpit is a separate
            # surface (gecx:companion-ui=react), selected by deployment
            # config, not a runtime toggle.
            await expect(
                page.get_by_role("button", name="Replay view", exact=True)
            ).to_have_count(0)
            await expect(
                page.get_by_role("button", name="Live module", exact=True)
            ).to_have_count(0)

            assert not errors, f"page errors: {errors}"
            await browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)
    print(f"PASS — report under {out}")


if __name__ == "__main__":
    asyncio.run(main())
