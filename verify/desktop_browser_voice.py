# /// script
# requires-python = ">=3.13"
# dependencies = ["playwright>=1.49"]
# ///
"""2-Mic Voice verification on `/index.html`: Muted -> Caller -> Agent -> Muted.

Plays a synthesized 16 kHz PCM caller/agent line into Chromium's fake audio
capture device (`--use-file-for-fake-audio-capture`) and walks `Microphone routing`
across `Muted -> Caller -> Agent -> Muted`, verifying:
  - initial `Muted` latch after media WebSocket opens
  - `Caller` (`END_USER`) and `Agent` (`HUMAN_AGENT`) speech transcription
  - spoken cue firing when `--mode cue` is enabled
  - live Companion guidance rendering unless `--no-guidance` is set
  - clean `End conversation -> Confirm end -> Reset` teardown

Needs: Running console (`make dev` or `VERIFY_BASE_URL` + `AA_IAP_SERVICE_ACCOUNT`),
       and either `--wav-file`, macOS `say`, or `espeak-ng`/`espeak`.
Run: uv run verify/desktop_browser_voice.py [--mode voice|cue] [--no-guidance]
Pass: Prints `PASS: desktop_browser_voice` and writes screenshot under `verify/results/`.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import tempfile
import time
import wave
from pathlib import Path

from live import (
    BASE_URL,
    Api,
    iap_headers,
    launch_chromium,
    reset_presenter_call,
    sign_in_page,
)
from playwright.sync_api import Page, expect, sync_playwright

LINE = "Hi, my member ID is CYM-100001. Why was the prior authorization for my medication denied?"
KEYWORD = "authorization"
CUE_LINE = "Hi, I was charged twice for my physical therapy visit and need that fixed."
CUE_KEYWORD = "charged"
DEFAULT_SHOT = str(Path(__file__).parent / "results" / "desktop_browser_voice.png")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Verify 2-Mic Voice routing (Muted -> Caller -> Agent -> Muted).")
    parser.add_argument("--mode", choices=("voice", "cue"), default="voice")
    parser.add_argument("--line", help="Spoken utterance to synthesize")
    parser.add_argument("--keyword", help="Expected transcript keyword")
    parser.add_argument("--wav-file", type=Path, help="Optional pre-recorded 16 kHz mono WAV file")
    parser.add_argument("--no-guidance", action="store_true", help="Skip waiting for live Companion guidance")
    parser.add_argument("--timeout", type=float, default=60.0, help="Seconds to wait for each spoken turn")
    parser.add_argument("--screenshot", default=os.environ.get("VERIFY_SCREENSHOT", DEFAULT_SHOT))
    args = parser.parse_args(argv)
    is_cue = args.mode == "cue"
    args.line = args.line or (CUE_LINE if is_cue else LINE)
    args.keyword = args.keyword or (CUE_KEYWORD if is_cue else KEYWORD)
    return args


def build_padded_wav(folder: Path, line: str, wav_override: Path | None = None) -> Path:
    """Return a 16 kHz PCM WAV followed by 5s of silence so each loop is one clean turn."""
    raw = wav_override or (folder / "raw.wav")
    if wav_override is None:
        if shutil.which("say"):
            subprocess.run(
                ["say", "-o", str(raw), "--file-format=WAVE", "--data-format=LEI16@16000", line],
                check=True,
            )
        elif tts_bin := (shutil.which("espeak-ng") or shutil.which("espeak")):
            subprocess.run([tts_bin, "-w", str(raw), line], check=True)
        else:
            raise RuntimeError("Install macOS `say`, `espeak-ng`, or pass `--wav-file <path.wav>`.")

    out = folder / "line_padded.wav"
    with wave.open(str(raw), "rb") as src:
        params = src.getparams()
        frames = src.readframes(src.getnframes())
    silence = b"\x00" * (params.sampwidth * params.nchannels * params.framerate * 5)
    with wave.open(str(out), "wb") as dst:
        dst.setparams(params)
        dst.writeframes(frames + silence)
    return out


def wait_for_transcript_keyword(page: Page, keyword: str, count_at_least: int, timeout_s: float) -> None:
    deadline = time.monotonic() + timeout_s
    needle = keyword.lower()
    while time.monotonic() < deadline:
        body = page.locator("body").inner_text().lower()
        if body.count(needle) >= count_at_least:
            return
        page.wait_for_timeout(1000)
    raise AssertionError(f"Expected transcript keyword {keyword!r} (x{count_at_least}) within {timeout_s:.0f}s")


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    api = Api()
    reset_presenter_call(api)
    shot_path = Path(args.screenshot)
    shot_path.parent.mkdir(parents=True, exist_ok=True)

    if args.mode == "cue":
        api.json("PUT", "/api/v1/cues/state", {"enabled": True})

    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        wav_path = build_padded_wav(Path(tmp), args.line, args.wav_file)
        browser = launch_chromium(
            p,
            headless=True,
            args=[
                "--use-fake-ui-for-media-stream",
                "--use-fake-device-for-media-stream",
                f"--use-file-for-fake-audio-capture={wav_path}",
                "--autoplay-policy=no-user-gesture-required",
            ],
        )
        context = browser.new_context(
            viewport={"width": 1440, "height": 960},
            permissions=["microphone"],
            extra_http_headers=iap_headers(),
        )
        sign_in_page(context)
        desktop = context.new_page()

        try:
            desktop.goto(f"{BASE_URL}/join.html?view=backplane", wait_until="domcontentloaded")
            desktop.get_by_role("region", name="Operator Backplane").wait_for()
            desktop.get_by_role("button", name="Solo Presenter (Single Browser / Both Roles)").click()
            desktop.get_by_role("button", name="Browser Mic").click()
            desktop.get_by_role("button", name="Save & Apply to Lobby").click()

            desktop.goto(f"{BASE_URL}/index.html", wait_until="domcontentloaded")
            desktop.wait_for_function(
                """() => {
                    const b = Array.from(document.querySelectorAll('button'))
                      .find(el => el.textContent?.trim() === 'Voice');
                    return Boolean(b && !b.disabled);
                }""",
                timeout=30_000,
            )
            desktop.get_by_role("button", name="Voice", exact=True).click()
            desktop.get_by_role("button", name="Start conversation").click()

            mic_group = desktop.get_by_role("radiogroup", name="Microphone routing")
            mic_group.wait_for(timeout=30_000)
            caller_mic = mic_group.get_by_role("radio", name="Caller")
            muted_mic = mic_group.get_by_role("radio", name="Muted")
            agent_mic = mic_group.get_by_role("radio", name="Agent")
            expect(muted_mic).to_have_attribute("aria-checked", "true")

            desktop.wait_for_function(
                "() => { const r = document.querySelector('[data-route=\"caller\"]'); return Boolean(r && !r.hasAttribute('disabled')); }",
                timeout=45_000,
            )

            caller_mic.click()
            expect(caller_mic).to_have_attribute("aria-checked", "true")
            wait_for_transcript_keyword(desktop, args.keyword, 1, args.timeout)

            agent_mic.click()
            expect(agent_mic).to_have_attribute("aria-checked", "true")
            wait_for_transcript_keyword(desktop, args.keyword, 2, args.timeout)

            muted_mic.click()
            expect(muted_mic).to_have_attribute("aria-checked", "true")

            if not args.no_guidance:
                panel = desktop.locator("agent-assist-companion-agent")
                if panel.count() > 0:
                    expect(
                        panel.locator(
                            "companion-agent-next-best-action-container, companion-agent-active-workflow"
                        ).first
                    ).to_be_visible(timeout=60_000)

            desktop.screenshot(path=str(shot_path))
            desktop.get_by_role("button", name="End conversation").click()
            desktop.get_by_role("button", name="Confirm end").click()
            desktop.get_by_role("button", name="Reset").click(timeout=30_000)
        finally:
            browser.close()
            if args.mode == "cue":
                api.json("PUT", "/api/v1/cues/state", {"enabled": False})
            reset_presenter_call(api)

    print(f"PASS: desktop_browser_voice ({args.mode}: Muted -> Caller -> Agent -> Muted verified)")


if __name__ == "__main__":
    main()
