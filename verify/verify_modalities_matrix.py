"""
Verifies: 80-backplane-server-persisted-modality-presets, 81-journey-readiness-matrix-parity, 82-end-to-end-modality-matrix-verification
Why: Proves that the Operator Backplane can switch the console across all 6 canonical Demo & Leave-Behind Modality Presets (`replay_showcase`, `solo_chat_live`, `solo_voice_dual_mic`, `paired_co_sell`, `customer_tenant_pilot`, `twilio_phone_desk`), dynamically stamp `<meta name="gecx:*">` tags into served HTML for independent browsers, evaluate per-journey readiness (`JourneyReadinessMatrix`), and enforce invite-link RBAC and live turn execution with zero uncaught page errors.
Needs: Local repository checkout (script automatically boots and tears down uvicorn hermetic_app and Vite dev server).
Run: uv run --project middleware/gateway --with playwright python3 verify/verify_modalities_matrix.py
Pass: Prints PASS for all 6 canonical modality presets and exits 0.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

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
            raise RuntimeError(
                f"Process exited early ({proc.returncode}) while waiting for {url}:\n{out}\n{err}"
            )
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


def read_meta(page: Page, name: str) -> str | None:
    return page.evaluate(
        """(metaName) => {
            const el = document.querySelector(`meta[name="${metaName}"]`);
            return el ? el.getAttribute("content") : null;
        }""",
        name,
    )


def wait_for_journey_state(page: Page, journey: str, expected: str, timeout_ms: int = 10_000) -> None:
    badge = page.get_by_test_id(f"journey-status-{journey}")
    badge.wait_for(timeout=timeout_ms)
    deadline = time.monotonic() + (timeout_ms / 1000.0)
    while time.monotonic() < deadline:
        txt = (badge.inner_text() or "").strip().upper()
        if txt == expected.upper():
            return
        time.sleep(0.15)
    actual = (badge.inner_text() or "").strip()
    raise AssertionError(f"Expected journey {journey} status {expected}, got {actual!r}")


def run_matrix_verification() -> None:
    gateway_port = pick_free_port()
    frontend_port = pick_free_port(preferred=5173)
    gateway_url = f"http://127.0.0.1:{gateway_port}"
    frontend_url = f"http://127.0.0.1:{frontend_port}"

    env = os.environ.copy()
    env["CONSOLE_BUILD_DIR"] = str(REPO_ROOT / "demo-build/demo-example/03-build")
    env["CONSOLE_GATEWAY_URL"] = gateway_url
    env["CONSOLE_ALLOWED_ORIGIN"] = frontend_url
    env["CLOUDSDK_CONFIG"] = "/__hermetic_acceptance_no_gcloud__"
    env["GOOGLE_APPLICATION_CREDENTIALS"] = "/__hermetic_acceptance_no_credentials__"

    node_version = (REPO_ROOT / ".node-version").read_text().strip()
    fnm_bin = shutil.which("fnm")
    vite_cmd = (
        [
            fnm_bin,
            "exec",
            "--using",
            node_version,
            "npm",
            "run",
            "dev",
            "--",
            "--host",
            "127.0.0.1",
            "--port",
            str(frontend_port),
            "--strictPort",
        ]
        if fnm_bin
        else [
            "npm",
            "run",
            "dev",
            "--",
            "--host",
            "127.0.0.1",
            "--port",
            str(frontend_port),
            "--strictPort",
        ]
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
        print(
            f"Waiting for localhost gateway (:{gateway_port}) and Vite dev server (:{frontend_port})..."
        )
        wait_for_http(f"{gateway_url}/api/v1/surface/metas", gateway_proc)
        wait_for_http(f"{frontend_url}/join.html", frontend_proc)
        print("Localhost modality matrix stack ready.")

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
            operator_ctx = browser.new_context(
                viewport={"width": 1440, "height": 900},
                permissions=["microphone"],
            )
            participant_ctx = browser.new_context(
                viewport={"width": 1440, "height": 900},
                permissions=["microphone"],
            )
            op_page = operator_ctx.new_page()
            part_page = participant_ctx.new_page()

            page_errors: list[str] = []
            op_page.on("pageerror", lambda err: page_errors.append(f"operator: {err}"))
            part_page.on("pageerror", lambda err: page_errors.append(f"participant: {err}"))

            # ------------------------------------------------------------------
            # Modality 1: replay_showcase (Zero-Risk Pitch — Replay / Guided)
            # ------------------------------------------------------------------
            op_page.goto(f"{frontend_url}/join.html?view=backplane", wait_until="domcontentloaded")
            op_page.get_by_test_id("backplane-preset-replay_showcase").wait_for()
            op_page.get_by_test_id("backplane-preset-replay_showcase").click()
            op_page.get_by_test_id("evaluate-journeys-live-btn").click()
            wait_for_journey_state(op_page, "replay_cockpit", "READY")

            # Verify independent participant browser receives dynamically stamped <meta name="gecx:*">
            part_page.goto(f"{frontend_url}/join.html", wait_until="domcontentloaded")
            assert read_meta(part_page, "gecx:seating") == "single-player"
            assert read_meta(part_page, "gecx:composers") == "agent-only"

            part_page.goto(f"{frontend_url}/guided.html?mode=demo", wait_until="domcontentloaded")
            part_page.get_by_role("button", name="Advance").wait_for()
            part_page.get_by_role("button", name="Advance").click()
            print("PASS [1/6]: Modality 1 — replay_showcase (replay_cockpit READY + dynamic metas + Guided Demo)")

            # ------------------------------------------------------------------
            # Modality 2: solo_chat_live (Solo Presenter — 2-Way Chat)
            # ------------------------------------------------------------------
            op_page.get_by_test_id("backplane-preset-solo_chat_live").click()
            op_page.get_by_test_id("evaluate-journeys-live-btn").click()
            wait_for_journey_state(op_page, "desktop_text", "READY")
            wait_for_journey_state(op_page, "paired_text", "BLOCKED")

            part_page.goto(f"{frontend_url}/join.html", wait_until="domcontentloaded")
            assert read_meta(part_page, "gecx:seating") == "single-player"
            assert read_meta(part_page, "gecx:composers") == "both"
            part_page.get_by_role("link", name="Open Solo Presenter Console").wait_for()
            assert part_page.get_by_role("button", name="Join as Caller").is_disabled()

            # Verify live 2-way composers on /index.html
            part_page.goto(f"{frontend_url}/index.html", wait_until="domcontentloaded")
            part_page.get_by_role("heading", name="Agent Assist Demo Console").wait_for()
            assert part_page.get_by_label("Caller message").is_visible()
            assert part_page.get_by_label("Agent message").is_visible()
            print("PASS [2/6]: Modality 2 — solo_chat_live (desktop_text READY + solo lobby + 2-way composers)")

            # ------------------------------------------------------------------
            # Modality 3: solo_voice_dual_mic (Solo Presenter — 2-Mic Voice)
            # ------------------------------------------------------------------
            op_page.get_by_test_id("backplane-preset-solo_voice_dual_mic").click()
            op_page.get_by_test_id("evaluate-journeys-live-btn").click()
            wait_for_journey_state(op_page, "desktop_voice", "READY")

            part_page.goto(f"{frontend_url}/join.html", wait_until="domcontentloaded")
            assert read_meta(part_page, "gecx:seating") == "single-player"
            assert read_meta(part_page, "gecx:transport") == "browser"
            assert read_meta(part_page, "gecx:composers") == "none"

            part_page.goto(f"{frontend_url}/index.html", wait_until="domcontentloaded")
            part_page.get_by_role("heading", name="Agent Assist Demo Console").wait_for()
            assert part_page.get_by_label("Caller message").count() == 0
            assert part_page.get_by_label("Agent message").count() == 0
            print("PASS [3/6]: Modality 3 — solo_voice_dual_mic (desktop_voice READY + audio-only metas)")

            # ------------------------------------------------------------------
            # Modality 4: paired_co_sell (2-Browser Live Role-Play)
            # ------------------------------------------------------------------
            op_page.get_by_test_id("backplane-preset-paired_co_sell").click()
            op_page.get_by_test_id("evaluate-journeys-live-btn").click()
            wait_for_journey_state(op_page, "paired_text", "READY")
            wait_for_journey_state(op_page, "paired_voice", "READY")
            wait_for_journey_state(op_page, "desktop_text", "BLOCKED")

            op_page.get_by_role("button", name="Save & Apply to Lobby").click()
            op_page.get_by_role("button", name="Join as Agent").wait_for()
            assert op_page.get_by_role("button", name="Join as Agent").is_enabled()

            part_page.goto(f"{frontend_url}/join.html", wait_until="domcontentloaded")
            assert read_meta(part_page, "gecx:seating") == "paired"
            assert read_meta(part_page, "gecx:transport") == "chooser"
            part_page.get_by_text("Signed room", exact=True).wait_for()
            assert part_page.get_by_role("button", name="Join as Caller").is_enabled()
            print("PASS [4/6]: Modality 4 — paired_co_sell (paired_text & paired_voice READY + 2-browser seats open)")

            # ------------------------------------------------------------------
            # Modality 5: customer_tenant_pilot (Customer Tenant Leave-Behind Invite-RBAC)
            # ------------------------------------------------------------------
            op_page.get_by_role("button", name="Backplane").click()
            op_page.get_by_test_id("backplane-preset-customer_tenant_pilot").wait_for()
            op_page.get_by_test_id("backplane-preset-customer_tenant_pilot").click()
            op_page.get_by_test_id("evaluate-journeys-live-btn").click()
            wait_for_journey_state(op_page, "paired_text", "READY")
            op_page.get_by_test_id("readiness-check-tenant_isolation").wait_for()

            op_page.get_by_role("tab", name="People & Invites").click()
            op_page.get_by_label("Email Address").fill("caller.matrix@customer.example.com")
            op_page.get_by_label("Role").select_option("caller")
            op_page.get_by_role("button", name="Generate 7-Day Invite Link").click()
            invite_el = op_page.locator("text=/^\\/invite\\//").first
            invite_el.wait_for()
            invite_path = invite_el.inner_text().strip()
            assert invite_path.startswith("/invite/")

            part_page.goto(f"{frontend_url}{invite_path}", wait_until="domcontentloaded")
            part_page.get_by_text("caller.matrix@customer.example.com (caller)").wait_for()
            part_page.get_by_text("Signed room", exact=True).wait_for()
            assert part_page.get_by_role("button", name="Backplane").count() == 0
            assert part_page.get_by_role("button", name="Join as Agent").count() == 0
            assert part_page.get_by_role("button", name="Join as Caller").is_enabled()

            forbidden_status = part_page.evaluate(
                """async () => {
                    const r = await fetch('/api/v1/backplane/presets');
                    return r.status;
                }"""
            )
            assert forbidden_status == 403, f"Expected 403 for caller role on /presets, got {forbidden_status}"
            print("PASS [5/6]: Modality 5 — customer_tenant_pilot (Invite-RBAC + tenant_isolation + caller confinement)")

            # ------------------------------------------------------------------
            # Modality 6: twilio_phone_desk (Twilio Phone-In Desk — Direct & VA Warm Handoff)
            # ------------------------------------------------------------------
            op_page.get_by_role("tab", name="Surface & Experience Setup").click()
            op_page.get_by_test_id("backplane-preset-twilio_phone_desk").wait_for()
            op_page.get_by_test_id("backplane-preset-twilio_phone_desk").click()
            op_page.get_by_test_id("evaluate-journeys-live-btn").click()
            wait_for_journey_state(op_page, "phone_direct_agent", "READY")
            wait_for_journey_state(op_page, "phone_va_first", "READY")

            metas_json = op_page.evaluate(
                """async () => {
                    const r = await fetch('/api/v1/surface/metas');
                    return await r.json();
                }"""
            )
            assert metas_json["gecx:seating"] == "single-player"
            assert metas_json["gecx:transport"] == "phone"
            assert metas_json["gecx:composers"] == "none"
            print("PASS [6/6]: Modality 6 — twilio_phone_desk (phone_direct_agent & phone_va_first READY + phone metas)")

            assert not page_errors, f"Uncaught page errors detected: {page_errors}"
            browser.close()
            print("\nALL 6 MODALITY PRESETS & JOURNEY READINESS CHECKS PASSED.")

    finally:
        for proc in (frontend_proc, gateway_proc):
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5.0)
                except subprocess.TimeoutExpired:
                    proc.kill()


if __name__ == "__main__":
    run_matrix_verification()
