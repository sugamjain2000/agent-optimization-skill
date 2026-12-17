# /// script
# requires-python = ">=3.13"
# dependencies = ["playwright>=1.49", "companion-gateway", "companion-replay"]
# [tool.uv.sources]
# companion-gateway = { path = "../middleware/gateway", editable = true }
# companion-replay = { path = "../middleware/replay", editable = true }
# ///
"""Surface-composition permutations against the real served bundle in a browser.

Verifies: the gateway stamps the ``gecx:*`` registry inside ``<head>`` of every
served page with ``Cache-Control: no-cache``; hosts read the metas before
hydration — composers ``none`` mounts no composer, ``chooser`` mounts the
operator transport control with the phone leg honest about readiness, seating
``single-player`` closes the paired room; the live UIM surface mints a
session-bound token and mounts the real connector; the console-composed Replay
host fails closed with a named error when no replay UIM runtime is composed; the React
(``assist_view=custom``) cockpit still drives a paired text call end to end.
Why: meta stamping, mount-order and the operator controls exist only at the
served page + browser boundary; unit tests stub them.
Needs: ``npm --prefix frontend run build`` output at ``frontend/dist/``;
Playwright's chromium; network access to www.gstatic.com for the real-module
scenario only. No cloud credentials — the synthetic provider seams from
``middleware/gateway/acceptance/hermetic_app.py`` satisfy the provider port.
Run: uv run verify/surface_permutations.py
Pass: exits 0; report under verify/results/surface_permutations/.
"""

import asyncio
import base64
import json
import re
import secrets
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

import uvicorn
from playwright.async_api import async_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "frontend/dist"
DIST_REPLAY = ROOT / "frontend/dist-replay"
GATEWAY = ROOT / "middleware/gateway"

# The gateway resolves the build directory relative to its installed package;
# under uv's ephemeral site-packages that is not this repo, so pin it.
import os

os.environ.setdefault("CONSOLE_BUILD_DIR", str(ROOT / "demo-build/03-build"))

sys.path.insert(0, str(GATEWAY))

from acceptance.hermetic_app import (  # noqa: E402
    _silent_audio_stream,
    _SyntheticProvider,
)
from acceptance.uim_upstream import CannedUimUpstream  # noqa: E402
from companion_gateway.config import (  # noqa: E402
    ConsoleConfig,
    FeatureConfig,
    PairedRuntimeConfig,
    PresenterRuntimeConfig,
    ProviderConfig,
    ReplayHostConfig,
    ServerConfig,
    SurfaceConfig,
    TelephonyConfig,
    UimConfig,
)
from companion_gateway.main import create_app  # noqa: E402
from companion_gateway.provider_events.decoder import decode_provider_event  # noqa: E402
from companion_gateway.provider_events.models import PubSubEnvelope  # noqa: E402
from companion_gateway.runtime.composition import (  # noqa: E402
    RuntimeCompositionError,
    RuntimeSecrets,
)
from fastapi import HTTPException, Response  # noqa: E402

REPORT = Path("verify/results/surface_permutations")

_PROJECT = "neutral-project"
_LOCATION = "us-central1"
_PROFILE_ID = "neutral-profile"
_SIGNING_KEY = b"audit-surface-signing-key-0123456789abcdef"

PAGES = (
    "index.html",
    "join.html",
    "join-uim.html",
    "demo.html",
    "catalog.html",
    "guided.html",
    "replay.html",
)


def free_port() -> int:
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    return port


def console_config(port: int, surface: dict[str, str], *, uim: bool, telephony: bool) -> ConsoleConfig:
    return ConsoleConfig(
        provider=ProviderConfig(
            project=_PROJECT,
            location=_LOCATION,
            conversation_profile_id=_PROFILE_ID,
        ),
        features=FeatureConfig(text=True, voice=True),
        surface=SurfaceConfig(**surface),
        server=ServerConfig(
            allowed_origin=f"http://127.0.0.1:{port}",
            static_root=DIST,
        ),
        paired=PairedRuntimeConfig(enabled=True, cookie_mode="loopback"),
        presenter=PresenterRuntimeConfig(enabled=True, local_admission=True),
        uim=UimConfig(enabled=uim),
        telephony=TelephonyConfig(enabled=telephony),
        replay=ReplayHostConfig(enabled=True, library="replay-library.json"),
    )


def build_app(config: ConsoleConfig, *, uim_upstream=None):
    provider = _SyntheticProvider()
    app = create_app(
        config,
        runtime_secrets=RuntimeSecrets(session_signing_key=_SIGNING_KEY),
        provider_client=provider,  # type: ignore[arg-type]
        uim_request_fn=uim_upstream.request if uim_upstream is not None else None,
        uim_token_source=uim_upstream if uim_upstream is not None else None,
    )
    media = app.state.runtime.media_service
    assert media is not None
    media.provider_stream_factory = _silent_audio_stream

    @app.post("/api/__acceptance/provider-events/{kind}", status_code=204)
    async def provider_event(kind: str, envelope: dict[str, Any]) -> Response:
        application = app.state.runtime.provider_application
        assert application is not None
        await application.ingest(
            decode_provider_event(PubSubEnvelope.model_validate(envelope), kind)  # type: ignore[arg-type]
        )
        return Response(status_code=204)

    # The greedy SPA static mount is registered inside create_app; the
    # acceptance probe must precede it in the route table or POST 405s.
    routes = app.router.routes
    mount_index = next(i for i, r in enumerate(routes) if getattr(r, "name", None) == "frontend")
    added = routes[-1:]
    del routes[-1:]
    routes[mount_index:mount_index] = added

    return app, provider


def serve(app, port: int) -> tuple[uvicorn.Server, threading.Thread]:
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(300):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/healthz", timeout=0.5)
            return server, thread
        except Exception:
            time.sleep(0.1)
    raise RuntimeError("console service did not become ready")


def get(origin: str, path: str) -> tuple[int, dict[str, str], bytes]:
    with urllib.request.urlopen(origin + path, timeout=10) as response:
        return response.status, {k.lower(): v for k, v in response.headers.items()}, response.read()


def assert_stamped(
    origin: str, surface: dict[str, str], companion_ui: str, pages: tuple[str, ...] = PAGES
) -> None:
    expected = {
        "gecx:composers": surface["composers"],
        "gecx:transport": surface["transport"],
        "gecx:seating": surface["seating"],
        "gecx:companion-ui": companion_ui,
    }
    for page in (*pages, "/"):
        status, headers, body = get(origin, page if page.startswith("/") else f"/{page}")
        assert status == 200, f"{page}: HTTP {status}"
        assert headers.get("cache-control") == "no-cache", f"{page}: {headers.get('cache-control')}"
        head = re.search(r"<head[^>]*>(.*?)</head>", body.decode(), re.S)
        assert head, f"{page}: no <head>"
        for name, value in expected.items():
            tag = f'<meta name="{name}" content="{value}">'
            assert tag in head.group(1), f"{page}: missing {tag}"


async def wait_console_ready(page) -> None:
    await expect(
        page.get_by_role("button", name="Start conversation", exact=True)
    ).to_be_visible(timeout=30_000)


def running(surface, *, uim=False, telephony=False):
    """One configured console service on a fresh port."""
    port = free_port()
    app, provider = build_app(console_config(port, surface, uim=uim, telephony=telephony))
    server, thread = serve(app, port)
    return server, thread, provider, f"http://127.0.0.1:{port}"


def stop(server, thread) -> None:
    server.should_exit = True
    thread.join(timeout=5)


async def scenario_baseline(browser, surface: dict[str, str]) -> None:
    """both/browser/paired — the standalone presenter both-roles console."""
    server, thread, _provider, origin = running(surface)
    try:
        assert_stamped(origin, surface, "uim")
        page = await browser.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(origin + "/index.html")
        await wait_console_ready(page)
        await expect(page.get_by_label("Caller message")).to_be_visible()
        await expect(page.get_by_label("Agent message")).to_be_visible()
        assert await page.get_by_text("Caller audio").count() == 0, "chooser mounted on pinned surface"
        join = await browser.new_page()
        await join.goto(origin + "/join.html")
        await expect(join.get_by_role("button", name="Join as Caller")).to_be_enabled(timeout=30_000)
        await expect(join.get_by_role("button", name="Join as Agent")).to_be_enabled()
        assert await join.get_by_text("single-player surface").count() == 0
        replay = await browser.new_page()
        await replay.goto(origin + "/replay.html")
        # The console composes Replay without a UIM runtime: the surface
        # resolves `uim`, the status probe 404s and the engine fails closed —
        # a named error with retry, never a silent renderer swap.
        status = replay.get_by_test_id("replay-status")
        await expect(status).to_have_attribute("data-replay-state", "error", timeout=15_000)
        await expect(
            status.get_by_text("replay runtime is not composed", exact=False)
        ).to_be_visible()
        await expect(
            replay.get_by_role("button", name="Retry Replay loading", exact=True)
        ).to_be_visible()
        assert not errors, f"page errors: {errors}"
        await page.close()
        await join.close()
        await replay.close()
        print("baseline (both/browser/paired): PASS")
    finally:
        stop(server, thread)


async def scenario_chooser(browser, surface: dict[str, str]) -> None:
    """none/chooser/single-player — audio-only surface, operator transport."""
    server, thread, _provider, origin = running(surface)
    try:
        assert_stamped(origin, surface, "uim")
        context = await browser.new_context(permissions=["microphone"])
        page = await context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(origin + "/index.html")
        await wait_console_ready(page)
        assert await page.get_by_label("Caller message").count() == 0, "caller composer on audio-only surface"
        assert await page.get_by_label("Agent message").count() == 0, "agent composer on audio-only surface"
        await page.get_by_role("button", name="Voice", exact=True).click()
        chooser = page.get_by_role("group", name="Caller audio transport")
        await expect(chooser).to_be_visible()
        await expect(chooser.get_by_role("button", name="Browser mic")).to_be_enabled()
        phone = chooser.get_by_role("button", name="Phone")
        await expect(phone).to_be_disabled()
        assert "not configured" in (await phone.get_attribute("title") or ""), (
            "phone option gave no reason for unavailability"
        )
        assert await chooser.get_by_text("Paired browser").count() == 0, (
            "paired seat offered on a single-player surface"
        )
        join = await context.new_page()
        await join.goto(origin + "/join.html")
        await expect(join.get_by_text("single-player surface", exact=False)).to_be_visible(timeout=30_000)
        await expect(join.get_by_role("button", name="Join as Caller")).to_be_disabled()
        await expect(join.get_by_role("button", name="Join as Agent")).to_be_disabled()
        assert not errors, f"page errors: {errors}"
        await context.close()
        print("chooser (none/chooser/single-player): PASS")
    finally:
        stop(server, thread)


async def scenario_agent_only(browser, surface: dict[str, str]) -> None:
    """agent-only — the caller composer stays unmounted."""
    server, thread, _provider, origin = running(surface)
    try:
        assert_stamped(origin, surface, "uim")
        page = await browser.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(origin + "/index.html")
        await wait_console_ready(page)
        assert await page.get_by_label("Caller message").count() == 0, (
            "caller composer mounted on agent-only surface"
        )
        await expect(page.get_by_label("Agent message")).to_be_visible()
        assert not errors, f"page errors: {errors}"
        await page.close()
        print("agent-only: PASS")
    finally:
        stop(server, thread)


async def scenario_voice_mic(browser, surface: dict[str, str]) -> None:
    """none/browser/single-player — an audio-only surface where the two-leg
    mic switch (Caller / Muted / Agent) and the cue watermark are the
    whole turn-input surface."""
    server, thread, _provider, origin = running(surface)
    try:
        assert_stamped(origin, surface, "uim")
        context = await browser.new_context(permissions=["microphone"])
        page = await context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(origin + "/index.html")
        await wait_console_ready(page)

        # Cue is mounted on this surface, wired and off by default.
        watermark = page.get_by_test_id("cue-service-watermark")
        await expect(watermark).to_be_visible()
        await expect(watermark.get_by_text("cueService = OFF")).to_be_visible()

        await page.get_by_role("button", name="Voice", exact=True).click()
        await page.get_by_role("button", name="Start conversation", exact=True).click()

        # The mic switcher — the voice equivalent of the two text composers —
        # is a latched three-position control (Caller | Muted | Agent) that
        # mounts once the media session is ready.
        switch = page.get_by_test_id("voice-mic-route")
        await expect(switch).to_be_visible(timeout=30_000)
        caller = switch.get_by_role("radio", name="Caller")
        muted = switch.get_by_role("radio", name="Muted")
        agent = switch.get_by_role("radio", name="Agent")
        await expect(caller).to_be_enabled(timeout=30_000)
        await expect(muted).to_have_attribute("aria-checked", "true")

        # Sliding to Caller latches the mic on the caller leg — no hold.
        await caller.click()
        await expect(caller).to_have_attribute("aria-checked", "true", timeout=10_000)

        # Sliding to Agent releases caller and latches agent; sliding to the
        # center mutes all — the mic routes nowhere.
        await agent.click()
        await expect(agent).to_have_attribute("aria-checked", "true", timeout=10_000)
        await muted.click()
        await expect(muted).to_have_attribute("aria-checked", "true", timeout=10_000)
        await expect(caller).to_have_attribute("aria-checked", "false")

        # The watermark activates the backend cue service at runtime.
        await watermark.get_by_text("cueService = OFF").click()
        await expect(watermark.get_by_text("cueService = ON")).to_be_visible()

        await page.get_by_role("button", name="End conversation", exact=True).click()
        await page.get_by_role("button", name="Confirm end", exact=True).click()
        assert not errors, f"page errors: {errors}"
        await context.close()
        print("voice-mic (none/browser/single-player): PASS")
    finally:
        stop(server, thread)


async def scenario_uim_live(browser, surface: dict[str, str]) -> None:
    """uim enabled — the real connector must mint a session token, mount, and
    bind the module to the call's conversation room on the console host."""
    upstream = CannedUimUpstream()
    port = free_port()
    app, provider = build_app(console_config(port, surface, uim=True, telephony=False), uim_upstream=upstream)
    server, thread = serve(app, port)
    origin = f"http://127.0.0.1:{port}"
    _provider = provider
    try:
        assert_stamped(origin, surface, "uim")
        _status, _headers, body = get(origin, "/api/readyz")
        assert json.loads(body)["capabilities"]["uim_connector"] == "ready"

        context = await browser.new_context(permissions=["microphone"])
        page = await context.new_page()
        errors: list[str] = []
        token_responses: list[dict[str, Any]] = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        async def record_token(response):
            body_json = None
            try:
                body_json = await response.json()
            except Exception:
                pass
            token_responses.append({"status": response.status, "body": body_json})

        page.on("response", lambda r: asyncio.ensure_future(record_token(r)) if "notifier-token" in r.url else None)

        await page.goto(origin + "/index.html")
        await wait_console_ready(page)
        await expect(page.locator("[data-testid='uim-assist-panel']")).to_be_visible(timeout=30_000)

        # The module needs a minted session token before the connector mounts.
        await page.wait_for_timeout(3000)
        minted = [r for r in token_responses if r["status"] == 200]
        assert minted, f"notifier-token never succeeded: {token_responses}"
        await expect(page.locator("agent-assist-companion-agent")).to_be_visible(timeout=60_000)

        # Start a text call: the synthetic provider binds a conversation; the
        # next token response must carry it so the host can join the room.
        await page.get_by_role("button", name="Start conversation", exact=True).click()
        await expect(page.get_by_text("Connected", exact=False).first).to_be_visible(timeout=30_000)
        await page.wait_for_timeout(3000)
        bound = [
            r for r in token_responses
            if r["status"] == 200 and isinstance(r["body"], dict) and r["body"].get("conversation")
        ]
        assert bound, f"no token response carried the bound conversation: {token_responses}"

        # A caller turn through the console composer registers the provider
        # message correlation suggestion events normalize against — and proves
        # the typed transcript path on the same call.
        await page.get_by_label("Caller message").fill("I need help with my bill")
        await page.get_by_label("Caller message").press("Enter")
        await expect(
            page.get_by_text("I need help with my bill", exact=False).first
        ).to_be_visible(timeout=30_000)

        # Hook the connector's DOM boundary before injecting: common.js
        # translates socket frames into CustomEvents on _uiModuleEventTarget.
        await page.evaluate(
            """() => {
                window.__msgs = [];
                const hook = () => {
                    const t = window._uiModuleEventTarget;
                    if (!t) { setTimeout(hook, 50); return; }
                    if (t.__hooked) return;
                    t.__hooked = true;
                    for (const name of ['new-message-received', 'new-suggestion-received',
                                        'conversation-lifecycle-received',
                                        'human-agent-assistant-received']) {
                        t.addEventListener(name, e => window.__msgs.push(name));
                    }
                };
                hook();
            }"""
        )

        # Inject a provider-shaped lifecycle + suggestion into ingress,
        # addressed to the bound conversation the token response named; the
        # notifier must relay them verbatim into the room the module joined.
        conversation = bound[-1]["body"]["conversation"]

        # The module joins the bound room asynchronously after the token
        # flips; relays with no joined room are dropped, so wait for the join.
        notifier = app.state.runtime.uim_notifier
        joined = await notifier.wait_for_join(conversation, after=0.0, timeout=30)
        assert joined, f"module never joined room {conversation}"

        def inject(payload: dict[str, Any], kind: str) -> None:
            envelope = {
                "message": {
                    "data": base64.b64encode(json.dumps(payload).encode()).decode(),
                    "messageId": f"audit-{secrets.token_hex(8)}",
                    "publishTime": "2026-09-16T12:00:00Z",
                    "attributes": {"source": "surface-audit"},
                },
                "subscription": f"projects/{_PROJECT}/subscriptions/surface-audit",
            }
            req = urllib.request.Request(
                f"{origin}/api/__acceptance/provider-events/{kind}",
                data=json.dumps(envelope).encode(),
                headers={"Content-Type": "application/json"},
            )
            urllib.request.urlopen(req, timeout=10)

        # The provider registered the caller turn's message name server-side.
        for _ in range(50):
            latest = _provider.latest_messages.get(conversation)
            if latest:
                break
            await asyncio.sleep(0.2)
        assert latest, f"no provider message recorded for {conversation}"

        inject(
            {"type": "CONVERSATION_STARTED", "conversation": conversation},
            "conversation",
        )
        inject(
            {
                "conversation": conversation,
                "participant": "END_USER",
                "suggestionResults": [
                    {
                        "generateCompanionSuggestionsResponse": {
                            "answerRecord": f"{conversation}/answerRecords/ar-audit",
                            "suggestionIndex": 0,
                            "latestMessage": latest,
                            "companionSuggestion": {
                                "guidances": [
                                    {
                                        "instructionSource": {
                                            "displayName": "Verify the request",
                                            "actions": [
                                                {"description": "Follow the approved neutral process."}
                                            ],
                                        },
                                        "suggestedAction": "Follow the approved neutral process.",
                                        "suggestedReply": "I'd be glad to help with that.",
                                        "suggestedQueriesAndAnswers": [],
                                        "suggestedWorkflows": [],
                                        "toolCalls": [],
                                    }
                                ]
                            },
                        }
                    }
                ],
            },
            "suggestion",
        )
        # The notifier relays `human-agent-assistant-event` frames into the
        # bound room; the real module consumes them internally — the observable
        # boundary is the rendered guidance card in the module DOM.
        try:
            await page.wait_for_function("() => (window.__msgs || []).length > 0", timeout=10_000)
        except Exception:
            pass
        seen = await page.evaluate("() => window.__msgs")
        await expect(
            page.get_by_text("Verify the request", exact=False).first
        ).to_be_visible(timeout=30_000)
        await page.screenshot(path=str(REPORT / "uim-live.png"), full_page=True)
        assert not [e for e in errors if "Socket is not initialized" not in e], (
            f"page errors: {errors}"
        )
        await context.close()
        print(f"uim-live: PASS (bus events observed: {seen})")
    finally:
        stop(server, thread)


def scenario_dev_mode() -> None:
    """`make dev` parity: the Vite server stamps the same gecx:* metas the
    gateway resolves, fetched live from /api/v1/surface/metas — without it dev
    pages silently fell back to flag defaults regardless of [surface]."""
    import subprocess

    surface = {"composers": "none", "transport": "chooser", "seating": "single-player"}
    server, thread, _provider, gw_origin = running(surface)
    vite_port = free_port()
    vite = None
    try:
        status, _headers, body = get(gw_origin, "/api/v1/surface/metas")
        assert status == 200, f"surface/metas: HTTP {status}"
        resolved = json.loads(body)
        expected = {
            "gecx:composers": surface["composers"],
            "gecx:transport": surface["transport"],
            "gecx:seating": surface["seating"],
            "gecx:companion-ui": "uim",
        }
        assert resolved == expected, f"surface/metas: {resolved}"

        env = dict(os.environ, CONSOLE_GATEWAY_URL=gw_origin)
        vite = subprocess.Popen(
            [
                "fnm", "exec", "--using", (ROOT / ".node-version").read_text().strip(),
                "npm", "--prefix", str(ROOT / "frontend"),
                "run", "dev", "--", "--host", "127.0.0.1",
                "--port", str(vite_port), "--strictPort",
            ],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        origin = f"http://127.0.0.1:{vite_port}"
        for _ in range(300):
            try:
                urllib.request.urlopen(f"{origin}/index.html", timeout=0.5)
                break
            except Exception:
                if vite.poll() is not None:
                    raise RuntimeError("vite dev server exited before serving")
                time.sleep(0.2)
        else:
            raise RuntimeError("vite dev server did not become ready")

        _status, _headers, body = get(origin, "/index.html")
        head = re.search(r"<head[^>]*>(.*?)</head>", body.decode(), re.S)
        assert head, "dev index.html: no <head>"
        for name, value in expected.items():
            tag = f'<meta name="{name}" content="{value}">'
            assert tag in head.group(1), f"dev index.html: missing {tag}"
        print("dev-mode metas (vite :5173 path): PASS")
    finally:
        if vite is not None:
            vite.terminate()
            vite.wait(timeout=10)
        stop(server, thread)


def scenario_telephony_closed() -> None:
    """[telephony] enabled without CONSOLE_TWILIO_* must fail startup closed."""
    try:
        build_app(
            console_config(
                free_port(),
                {"composers": "both", "transport": "chooser", "seating": "paired"},
                uim=False,
                telephony=True,
            )
        )
    except RuntimeCompositionError as error:
        assert "CONSOLE_TWILIO" in str(error)
        print("telephony-without-env: fails closed at startup — PASS")
        return
    raise AssertionError("telephony composed without CONSOLE_TWILIO_* env")


async def scenario_paired_react_smoke(browser, surface: dict[str, str]) -> None:
    """assist_view=custom (React cockpit) — paired text call end to end."""
    server, thread, _provider, origin = running(surface)
    try:
        agent_ctx = await browser.new_context()
        caller_ctx = await browser.new_context()
        for ctx in (agent_ctx, caller_ctx):
            await ctx.add_init_script(
                "window.localStorage.setItem('gecx.companion-ui', 'react')"
            )
        agent = await agent_ctx.new_page()
        caller = await caller_ctx.new_page()
        errors: list[str] = []
        agent.on("pageerror", lambda e: errors.append(f"agent: {e}"))
        caller.on("pageerror", lambda e: errors.append(f"caller: {e}"))
        await agent.goto(origin + "/join.html")
        await caller.goto(origin + "/join.html")
        await agent.get_by_role("button", name="Join as Agent").click()
        await caller.get_by_role("button", name="Join as Caller").click()
        await expect(agent.get_by_role("button", name="Go available")).to_be_visible(timeout=30_000)
        await agent.get_by_role("button", name="Go available").click()
        await expect(caller.get_by_role("button", name="Start text call")).to_be_enabled(timeout=30_000)
        await caller.get_by_role("button", name="Start text call").click()
        await expect(agent.get_by_role("button", name="Accept call")).to_be_visible(timeout=30_000)
        await agent.get_by_role("button", name="Accept call").click()
        await expect(agent.get_by_label("Agent message")).to_be_visible(timeout=30_000)
        await expect(caller.get_by_label("Caller message")).to_be_visible(timeout=30_000)
        assert await agent.locator("agent-assist-companion-agent").count() == 0, (
            "UIM element mounted on the React cockpit"
        )
        await caller.get_by_label("Caller message").fill("I need help with my bill")
        await caller.get_by_label("Caller message").press("Enter")
        await expect(
            agent.get_by_text("I need help with my bill", exact=False).first
        ).to_be_visible(timeout=30_000)
        assert not errors, f"page errors: {errors}"
        await agent_ctx.close()
        await caller_ctx.close()
        print("paired react smoke: PASS")
    finally:
        stop(server, thread)


def scenario_replay_metas() -> None:
    """The standalone Replay service stamps its own surface registry."""
    from companion_replay.app import create_app as create_replay_app
    from companion_replay.package import ReplayConfig

    port = free_port()
    app = create_replay_app(
        ReplayConfig(
            library=ROOT / "demo-build/demo-example/03-build/companion-replay/replay-library.json",
            contract_root=ROOT / "middleware/gateway/src",
            catalog=ROOT / "middleware/replay/recording-shapes/catalog.json",
            static_dir=DIST_REPLAY,
        )
    )
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(300):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/readyz", timeout=0.5)
            break
        except Exception:
            time.sleep(0.1)
    origin = f"http://127.0.0.1:{port}"
    try:
        assert_stamped(
            origin,
            {"composers": "none", "transport": "browser", "seating": "single-player"},
            "uim",
            pages=("replay.html",),
        )
        print("replay-standalone metas: PASS")
    finally:
        stop(server, thread)


async def main() -> None:
    if not (DIST / "index.html").is_file():
        raise SystemExit("frontend/dist/index.html missing — run npm --prefix frontend run build")
    REPORT.mkdir(parents=True, exist_ok=True)
    scenario_telephony_closed()
    scenario_replay_metas()
    scenario_dev_mode()
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"]
        )
        try:
            await scenario_baseline(browser, {"composers": "both", "transport": "browser", "seating": "paired"})
            await scenario_chooser(browser, {"composers": "none", "transport": "chooser", "seating": "single-player"})
            await scenario_agent_only(browser, {"composers": "agent-only", "transport": "browser", "seating": "paired"})
            await scenario_voice_mic(browser, {"composers": "none", "transport": "browser", "seating": "single-player"})
            await scenario_paired_react_smoke(browser, {"composers": "both", "transport": "browser", "seating": "paired"})
            await scenario_uim_live(browser, {"composers": "both", "transport": "browser", "seating": "paired"})
        finally:
            await browser.close()
    print(f"PASS — report under {REPORT}")


if __name__ == "__main__":
    asyncio.run(main())
