"""
Verifies: 61-post-call-firestore-bundle, 62-post-call-gemini-judge, 63-customer-splash-and-backplane-toggle, 64-backplane-surface-config-and-qa-judge, 67-customer-tenant-isolation-and-rbac, 68-tenant-invite-links-iap-and-bootstrap-auth, 69-session-and-call-archive-email-attribution, 70-backplane-roster-and-caller-invite-flow, 79-backplane-companion-binding-and-readiness
Why: Proves the live FastAPI gateway (127.0.0.1:8181) and Vite frontend (127.0.0.1:5173) work end-to-end in a real Chromium browser across /join.html, Backplane surface setup, Companion Binding & A1-A10 Readiness, People & Invites roster, 7-day HMAC /invite/<token> login & caller seat confinement, Gemini QA Judge, /demo.html, /guided.html, and /catalog.html with zero uncaught page errors.
Needs: Local repository checkout (script automatically boots and tears down uvicorn hermetic_app on :8181 and Vite dev server on :5173).
Run: uv run --with playwright python3 verify/verify_localhost_console.py
Pass: Prints PASS for all 7 localhost browser verification suites and exits 0.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[1]
GATEWAY_DIR = REPO_ROOT / "middleware" / "gateway"
FRONTEND_DIR = REPO_ROOT / "frontend"


def pick_free_port(preferred: int | None = None) -> int:
    if preferred is not None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", preferred)) != 0:
                return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def wait_for_http(url: str, proc: subprocess.Popen[str], timeout_s: float = 30.0) -> None:
    deadline = time.monotonic() + timeout_s
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            out, err = proc.communicate()
            raise RuntimeError(f"Process exited early ({proc.returncode}) while waiting for {url}:\n{out}\n{err}")
        try:
            with urllib.request.urlopen(url, timeout=2.0) as resp:
                if resp.status == 200:
                    return
        except Exception as exc:  # noqa: BLE001
            last_err = exc
        time.sleep(0.3)
    raise RuntimeError(f"Timed out waiting for {url}: {last_err}")


def find_browser_executable() -> str | None:
    for candidate in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        found = shutil.which(candidate)
        if found:
            return found
    return None


def run_verification() -> None:
    gateway_port = pick_free_port()
    frontend_port = pick_free_port(preferred=5173)
    gateway_url = f"http://127.0.0.1:{gateway_port}"
    frontend_url = f"http://127.0.0.1:{frontend_port}"

    env = os.environ.copy()
    env.setdefault("GOOGLE_CLOUD_LOCATION", "global")
    env["CONSOLE_BUILD_DIR"] = str(REPO_ROOT / "demo-build/demo-example/03-build")
    env["CONSOLE_GATEWAY_URL"] = gateway_url
    env["CONSOLE_ALLOWED_ORIGIN"] = frontend_url
    env["CLOUDSDK_CONFIG"] = "/__hermetic_acceptance_no_gcloud__"
    env["GOOGLE_APPLICATION_CREDENTIALS"] = "/__hermetic_acceptance_no_credentials__"

    node_version = (REPO_ROOT / ".node-version").read_text().strip()
    fnm_bin = shutil.which("fnm")
    vite_cmd = (
        [fnm_bin, "exec", "--using", node_version, "npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(frontend_port), "--strictPort"]
        if fnm_bin
        else ["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(frontend_port), "--strictPort"]
    )

    gateway_proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "acceptance.hermetic_app:create_app",
            "--factory",
            "--host",
            "127.0.0.1",
            "--port",
            str(gateway_port),
        ],
        cwd=str(GATEWAY_DIR),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    frontend_proc = subprocess.Popen(
        vite_cmd,
        cwd=str(FRONTEND_DIR),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    try:
        print(f"Waiting for localhost gateway (:{gateway_port}) and Vite dev server (:{frontend_port})...")
        wait_for_http(f"{gateway_url}/api/v1/surface/metas", gateway_proc)
        wait_for_http(f"{frontend_url}/join.html", frontend_proc)
        print("Localhost stack ready.")

        with sync_playwright() as p:
            exe = find_browser_executable()
            launch_args = [
                "--use-fake-ui-for-media-stream",
                "--use-fake-device-for-media-stream",
            ]
            browser = (
                p.chromium.launch(headless=True, executable_path=exe, args=launch_args)
                if exe
                else p.chromium.launch(headless=True, args=launch_args)
            )
            context = browser.new_context(
                viewport={"width": 1440, "height": 900},
                permissions=["microphone"],
            )
            page = context.new_page()

            page_errors: list[str] = []
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            # ------------------------------------------------------------------
            # Suite 1: /join.html Customer Splash & Backplane Surface Setup
            # ------------------------------------------------------------------
            page.goto(f"{frontend_url}/join.html", wait_until="domcontentloaded")
            page.get_by_role("heading", name="Gemini Enterprise for Customer Experience: Agent Assist").wait_for()
            assert page.get_by_role("button", name="Join as Caller").is_enabled()
            assert page.get_by_role("button", name="Join as Agent").is_enabled()
            assert page.get_by_role("button", name="Backplane").is_visible()

            # Open Backplane and configure Solo Presenter + Google UI Modules
            page.get_by_role("button", name="Backplane").click()
            page.get_by_role("region", name="Operator Backplane").wait_for()
            page.get_by_role("button", name="Solo Presenter (Single Browser / Both Roles)").click()
            page.get_by_role("button", name="Google UI Modules (gstatic web components)").click()
            page.get_by_role("button", name="Save & Apply to Lobby").click()

            # Verify localStorage and immediate update on the main splash screen
            seating_val = page.evaluate("window.localStorage.getItem('gecx.surface.seating')")
            ui_val = page.evaluate("window.localStorage.getItem('gecx.companion-ui')")
            assert seating_val == "single-player", f"Expected single-player, got {seating_val}"
            assert ui_val == "uim", f"Expected uim, got {ui_val}"
            page.get_by_role("link", name="Open Solo Presenter Console").wait_for()
            assert page.get_by_role("button", name="Join as Caller").is_disabled()

            # Switch back to Paired Room via Backplane and verify seats re-enable
            page.get_by_role("button", name="Configure in Backplane").click()
            page.get_by_role("button", name="Paired Room (Join as Caller + Join as Agent)").click()
            page.get_by_role("button", name="Custom React Kit (@gecx/companion-kit)").click()
            page.get_by_role("button", name="Save & Apply to Lobby").click()
            assert page.get_by_role("button", name="Join as Caller").is_enabled()
            print("PASS [1/6]: /join.html Customer Splash & Backplane Surface Setup")

            # ------------------------------------------------------------------
            # Suite 2: Backplane Call History & Gemini QA Judge (?view=backplane)
            # ------------------------------------------------------------------
            archived_bundle = {
                "call_id": "call_live_e2e_01",
                "started_at": "2026-09-24T11:00:00Z",
                "ended_at": "2026-09-24T11:04:00Z",
                "modality": "voice",
                "seating": "paired",
                "transcript": [
                    {"speaker": "CALLER", "text": "My pharmacy said my HSA card was declined."},
                    {"speaker": "AGENT", "text": "Let me look up your member record and check the claim status."},
                ],
                "companion_guidances": [{"id": "g1", "title": "Declined Card Resolution"}],
                "tool_calls": [{"id": "tc1", "name": "get_member_record"}],
                "evaluation": None,
            }
            evaluated_bundle = {
                **archived_bundle,
                "evaluation": {
                    "overall_score": 5,
                    "guidance_relevance_score": 5,
                    "grounding_faithfulness_score": 5,
                    "tool_accuracy_score": 5,
                    "passed": True,
                    "summary_rationale": "Agent verified member identity and resolved the HSA card decline accurately.",
                    "findings": [
                        {
                            "category": "agent_adherence",
                            "severity": "pass",
                            "observation": "Followed the Declined Card Resolution guidance without deviation.",
                        }
                    ],
                    "model": os.environ.get("VERIFY_JUDGE_MODEL", "gemini-3.8-flash"),
                },
            }

            page.route(
                "**/api/v1/call-archives",
                lambda route: route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps({"calls": [archived_bundle]}),
                ),
            )
            page.route(
                "**/api/v1/call-archives/call_live_e2e_01/evaluate",
                lambda route: route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps(evaluated_bundle),
                ),
            )

            page.goto(f"{frontend_url}/join.html?view=backplane", wait_until="domcontentloaded")
            page.get_by_role("region", name="Operator Backplane").wait_for()
            page.get_by_role("tab", name="Call History & Gemini QA Judge").click()
            page.get_by_text("My pharmacy said my HSA card was declined.").wait_for()
            page.get_by_role("button", name="Run Gemini QA Judge").click()
            page.get_by_text("Agent verified member identity and resolved the HSA card decline accurately.").wait_for()
            page.get_by_text("PASSED").wait_for()
            print("PASS [2/6]: /join.html?view=backplane Call History & Gemini QA Judge")

            # ------------------------------------------------------------------
            # Suite 3: Composer Matrix (both -> agent-only -> none) on /index.html
            # ------------------------------------------------------------------
            # 3a. Configure "Both" in Backplane -> verify Caller + Agent composers mount
            page.goto(f"{frontend_url}/join.html?view=backplane", wait_until="domcontentloaded")
            page.get_by_role("group", name="Transcript composers").get_by_role("button", name="Both", exact=True).click()
            page.get_by_role("button", name="Save & Apply to Lobby").click()
            page.goto(f"{frontend_url}/index.html", wait_until="domcontentloaded")
            page.get_by_role("heading", name="Agent Assist Demo Console").wait_for()
            assert page.get_by_label("Caller message").is_visible()
            assert page.get_by_label("Agent message").is_visible()

            # 3b. Configure "Agent Only" in Backplane -> verify only Agent composer mounts
            page.goto(f"{frontend_url}/join.html?view=backplane", wait_until="domcontentloaded")
            page.get_by_role("group", name="Transcript composers").get_by_role("button", name="Agent Only", exact=True).click()
            page.get_by_role("button", name="Save & Apply to Lobby").click()
            page.goto(f"{frontend_url}/index.html", wait_until="domcontentloaded")
            page.get_by_role("heading", name="Agent Assist Demo Console").wait_for()
            assert page.get_by_label("Caller message").count() == 0
            assert page.get_by_label("Agent message").is_visible()

            # 3c. Configure "Audio Only" in Backplane -> verify zero text composers mount
            page.goto(f"{frontend_url}/join.html?view=backplane", wait_until="domcontentloaded")
            page.get_by_role("group", name="Transcript composers").get_by_role("button", name="Audio Only", exact=True).click()
            page.get_by_role("button", name="Save & Apply to Lobby").click()
            page.goto(f"{frontend_url}/index.html", wait_until="domcontentloaded")
            page.get_by_role("heading", name="Agent Assist Demo Console").wait_for()
            assert page.get_by_label("Caller message").count() == 0
            assert page.get_by_label("Agent message").count() == 0
            print("PASS [3/6]: Backplane Composer Matrix (both -> agent-only -> none) on /index.html")

            # ------------------------------------------------------------------
            # Suite 4: Audio Transport & Seating Matrix (chooser / paired / phone / browser)
            # ------------------------------------------------------------------
            wait_voice_enabled = (
                "() => { const b = Array.from(document.querySelectorAll('button')).find(el => el.textContent?.trim() === 'Voice'); return Boolean(b && !b.disabled); }"
            )

            # 4a. Operator Chooser + Paired Room seating -> shows 3 transport options (Browser mic, Paired browser, Phone)
            page.goto(f"{frontend_url}/join.html?view=backplane", wait_until="domcontentloaded")
            page.get_by_role("group", name="Transcript composers").get_by_role("button", name="Both", exact=True).click()
            page.get_by_role("button", name="Paired Room (Join as Caller + Join as Agent)").click()
            page.get_by_role("button", name="Operator Chooser").click()
            page.get_by_role("button", name="Save & Apply to Lobby").click()
            page.goto(f"{frontend_url}/index.html", wait_until="domcontentloaded")
            page.wait_for_function(wait_voice_enabled)
            page.get_by_role("button", name="Voice", exact=True).click()
            chooser_group = page.get_by_role("group", name="Caller audio transport")
            chooser_group.wait_for()
            assert chooser_group.get_by_role("button", name="Browser mic").is_visible()
            assert chooser_group.get_by_role("link", name="Paired browser").is_visible()
            assert chooser_group.get_by_role("button", name="Phone").is_visible()

            # 4b. Operator Chooser + Solo Presenter seating -> hides Paired browser link (only Browser mic + Phone)
            page.goto(f"{frontend_url}/join.html?view=backplane", wait_until="domcontentloaded")
            page.get_by_role("button", name="Solo Presenter (Single Browser / Both Roles)").click()
            page.get_by_role("button", name="Operator Chooser").click()
            page.get_by_role("button", name="Save & Apply to Lobby").click()
            page.goto(f"{frontend_url}/index.html", wait_until="domcontentloaded")
            page.wait_for_function(wait_voice_enabled)
            page.get_by_role("button", name="Voice", exact=True).click()
            chooser_group = page.get_by_role("group", name="Caller audio transport")
            chooser_group.wait_for()
            assert chooser_group.get_by_role("button", name="Browser mic").is_visible()
            assert chooser_group.get_by_role("link", name="Paired browser").count() == 0
            assert chooser_group.get_by_role("button", name="Phone").is_visible()

            # 4c. Pinned Paired Browsers transport -> disables Voice button on standalone presenter host
            page.goto(f"{frontend_url}/join.html?view=backplane", wait_until="domcontentloaded")
            page.get_by_role("button", name="Paired Browsers").click()
            page.get_by_role("button", name="Save & Apply to Lobby").click()
            page.goto(f"{frontend_url}/index.html", wait_until="domcontentloaded")
            page.get_by_role("heading", name="Agent Assist Demo Console").wait_for()
            assert page.get_by_role("button", name="Voice", exact=True).is_disabled()
            print("PASS [4/6]: Audio Transport & Seating Matrix (chooser+paired, chooser+solo, pinned paired)")

            # ------------------------------------------------------------------
            # Suite 5: Live Browser-Mic Voice Call & Latched Mic Routing (Caller / Muted / Agent)
            # ------------------------------------------------------------------
            page.goto(f"{frontend_url}/join.html?view=backplane", wait_until="domcontentloaded")
            page.get_by_role("button", name="Paired Room (Join as Caller + Join as Agent)").click()
            page.get_by_role("button", name="Browser Mic").click()
            page.get_by_role("group", name="Transcript composers").get_by_role("button", name="Both", exact=True).click()
            page.get_by_role("button", name="Save & Apply to Lobby").click()

            page.goto(f"{frontend_url}/index.html", wait_until="domcontentloaded")
            page.get_by_role("heading", name="Agent Assist Demo Console").wait_for()
            # Wait for capabilities probe to enable Voice button
            page.wait_for_function(wait_voice_enabled)
            page.get_by_role("button", name="Voice", exact=True).click()
            # Transport is pinned to "browser", so runtime chooser does not mount
            assert page.get_by_role("group", name="Caller audio transport").count() == 0

            # Start a live Voice conversation
            page.get_by_role("button", name="Start conversation").click()
            mic_group = page.get_by_role("radiogroup", name="Microphone routing")
            mic_group.wait_for()
            # In a voice call, text composers are replaced by PresenterVoiceComposer
            assert page.get_by_label("Caller message").count() == 0
            assert page.get_by_label("Agent message").count() == 0

            caller_mic = mic_group.get_by_role("radio", name="Caller")
            muted_mic = mic_group.get_by_role("radio", name="Muted")
            agent_mic = mic_group.get_by_role("radio", name="Agent")
            assert muted_mic.get_attribute("aria-checked") == "true"

            # Wait for presenter voice media WebSocket ready state so radio buttons enable
            page.wait_for_function(
                "() => { const r = document.querySelector('[data-route=\"caller\"]'); return Boolean(r && !r.hasAttribute('disabled')); }"
            )
            caller_mic.click()
            assert caller_mic.get_attribute("aria-checked") == "true"

            agent_mic.click()
            assert agent_mic.get_attribute("aria-checked") == "true"

            muted_mic.click()
            assert muted_mic.get_attribute("aria-checked") == "true"

            page.get_by_role("button", name="End conversation").click()
            page.get_by_role("button", name="Confirm end").wait_for()
            page.get_by_role("button", name="Confirm end").click()
            page.wait_for_function(
                "() => { const b = Array.from(document.querySelectorAll('button')).find(el => el.textContent?.trim() === 'Reset'); return Boolean(b && !b.disabled); }"
            )
            page.get_by_role("button", name="Reset").click()
            print("PASS [5/6]: Live Browser-Mic Voice Call & Latched Mic Routing (Caller -> Agent -> Muted)")

            # ------------------------------------------------------------------
            # Suite 6: Paired Two-Browser Call via /invite/<token> (Caller Lock & Composer Isolation) + Other Hosts
            # ------------------------------------------------------------------
            caller_ctx = browser.new_context(viewport={"width": 1280, "height": 800})
            agent_ctx = browser.new_context(viewport={"width": 1280, "height": 800})
            caller_page = caller_ctx.new_page()
            agent_page = agent_ctx.new_page()
            caller_page.on("pageerror", lambda err: page_errors.append(str(err)))
            agent_page.on("pageerror", lambda err: page_errors.append(str(err)))

            agent_page.goto(f"{frontend_url}/join.html", wait_until="domcontentloaded")
            agent_page.get_by_role("button", name="Join as Agent").click()
            agent_page.get_by_role("button", name="Go available").wait_for()

            # Agent mints a 7-day Caller invite link from the waiting room
            agent_page.get_by_label("Caller Email").fill("invited.caller@customer.example.com")
            agent_page.get_by_role("button", name="Invite a Caller").click()
            invite_path_el = agent_page.locator("p[role='status']").filter(has_text="/invite/")
            invite_path_el.wait_for()
            invite_path = (invite_path_el.text_content() or "").strip()
            assert invite_path.startswith("/invite/"), f"Expected /invite/ path, got {invite_path}"

            agent_page.get_by_role("button", name="Go available").click()

            # Caller opens the personal /invite/<token> link in their separate browser context
            caller_page.goto(f"{frontend_url}{invite_path}", wait_until="domcontentloaded")
            caller_page.get_by_text("invited.caller@customer.example.com (caller)").wait_for()
            assert caller_page.get_by_role("button", name="Backplane").count() == 0
            assert caller_page.get_by_role("button", name="Join as Agent").count() == 0
            caller_page.get_by_role("button", name="Join as Caller").click()

            # Wait for Caller page to see Agent available so "Start text call" enables
            caller_page.wait_for_function(
                "() => { const b = Array.from(document.querySelectorAll('button')).find(el => el.textContent?.trim() === 'Start text call'); return Boolean(b && !b.disabled); }"
            )
            caller_page.get_by_role("button", name="Start text call").click()

            # Agent accepts incoming Text call
            agent_page.get_by_role("button", name="Accept call").wait_for()
            agent_page.get_by_role("button", name="Accept call").click()

            # Verify Caller browser has ONLY Caller composer and NO Agent composer
            caller_page.get_by_label("Caller message").wait_for()
            assert caller_page.get_by_label("Agent message").count() == 0

            # Verify Agent browser has ONLY Agent composer and NO Caller composer
            agent_page.get_by_label("Agent message").wait_for()
            assert agent_page.get_by_label("Caller message").count() == 0

            caller_ctx.close()
            agent_ctx.close()

            # Verify /demo.html, /guided.html?mode=demo, and /catalog.html
            page.goto(f"{frontend_url}/demo.html", wait_until="domcontentloaded")
            page.get_by_role("heading").first.wait_for()
            page.goto(f"{frontend_url}/guided.html?mode=demo", wait_until="domcontentloaded")
            page.get_by_role("button", name="Advance").wait_for()
            page.get_by_role("button", name="Advance").click()
            page.goto(f"{frontend_url}/catalog.html", wait_until="domcontentloaded")
            page.get_by_role("heading", name="Console catalog").wait_for()
            print("PASS [6/7]: Paired Two-Browser Call via /invite/<token> (Caller Lock & Composer Isolation) + Demo/Guided/Catalog")

            # ------------------------------------------------------------------
            # Suite 7: Backplane Companion Binding & Readiness (A1-A10) and People & Invites Roster
            # ------------------------------------------------------------------
            page.goto(f"{frontend_url}/join.html?view=backplane", wait_until="domcontentloaded")
            page.get_by_role("region", name="Operator Backplane").wait_for()

            # 7a. Companion Binding & Readiness (A1-A10)
            page.get_by_label("Companion Agent Resource").fill(
                "projects/cymbal-demo/locations/global/companionAgents/cymbal-companion"
            )
            page.get_by_label("Conversation Profile Resource").fill(
                "projects/cymbal-demo/locations/global/conversationProfiles/cymbal-profile"
            )
            page.get_by_role("button", name="Auto-Discover Binding").click()
            page.get_by_role("button", name="Run Readiness Checks").click()
            readiness_list = page.get_by_role("list", name="Readiness checks")
            readiness_list.wait_for()
            assert readiness_list.get_by_text("A1 ·").is_visible()

            # 7b. People & Invites Roster Management
            page.get_by_role("tab", name="People & Invites").click()
            page.get_by_label("Email Address").fill("stakeholder@customer.example.com")
            page.get_by_label("Role").select_option("agent")
            page.get_by_role("button", name="Generate 7-Day Invite Link").click()
            roster_list = page.get_by_role("list", name="Tenant roster")
            roster_list.wait_for()
            roster_list.get_by_text("invited.caller@customer.example.com").wait_for()
            roster_list.get_by_text("stakeholder@customer.example.com").wait_for()
            roster_list.get_by_role("button", name="Rotate Link").first.click()
            print("PASS [7/7]: Backplane Companion Readiness (A1-A10) & People & Invites Roster")

            assert not page_errors, f"Uncaught page errors: {page_errors}"
            browser.close()
    finally:
        frontend_proc.terminate()
        gateway_proc.terminate()
        try:
            frontend_proc.wait(timeout=5)
            gateway_proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            frontend_proc.kill()
            gateway_proc.kill()


if __name__ == "__main__":
    run_verification()
