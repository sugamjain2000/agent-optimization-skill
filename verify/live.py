"""Shared live verification helpers for Agent Assist Demo Console.

Provides:
  - `BASE_URL` (default `http://127.0.0.1:8181`, override via `VERIFY_BASE_URL`)
  - `iap_headers()`: mints short-lived IAP bearer JWTs via `gcloud iam service-accounts sign-jwt`
    when `AA_IAP_SERVICE_ACCOUNT` (or `GECX_IAP_SERVICE_ACCOUNT`) is set on non-local targets
  - `sign_in_page(context)`: attaches operator/tenant cookies when configured and strips
    `Authorization` headers from off-origin subrequests (e.g. `www.gstatic.com` UIM bundles)
  - `Api`: cookie-preserving JSON HTTP helper with same-origin + IAP headers
  - `reset_presenter_call(api)` & `trigger_paired_caller_offer(browser)`: clean lifecycle helpers
"""

from __future__ import annotations

import http.cookiejar
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

BASE_URL = os.environ.get("VERIFY_BASE_URL", "http://127.0.0.1:8181").rstrip("/")
LOCAL = BASE_URL.startswith(("http://127.0.0.1", "http://localhost"))
SESSION_FILE = Path(__file__).resolve().parent / "results" / ".operator-session.json"


def find_browser_executable() -> str | None:
    """Return a system Chrome/Chromium binary when present, else None (Playwright bundled)."""
    for candidate in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        found = shutil.which(candidate)
        if found:
            return found
    return None


def launch_chromium(playwright: Any, *, headless: bool = True, args: list[str] | None = None) -> Any:
    """Launch Chromium portably across CloudTop Linux and macOS."""
    extra_args = list(args or [])
    exe = find_browser_executable()
    if exe:
        return playwright.chromium.launch(headless=headless, executable_path=exe, args=extra_args)
    return playwright.chromium.launch(headless=headless, args=extra_args)


def iap_headers() -> dict[str, str]:
    """Return an IAP-accepted Bearer token header when service-account signing is configured."""
    account = (
        os.environ.get("AA_IAP_SERVICE_ACCOUNT")
        or os.environ.get("GECX_IAP_SERVICE_ACCOUNT")
        or ""
    ).strip()
    if not account or LOCAL:
        return {}
    now = int(time.time())
    claims = {
        "iss": account,
        "sub": account,
        "aud": f"{BASE_URL}/*",
        "iat": now,
        "exp": now + 3000,
    }
    project = account.split("@", 1)[-1].split(".", 1)[0]
    with tempfile.TemporaryDirectory() as tmp:
        claims_file = Path(tmp) / "claims.json"
        jwt_file = Path(tmp) / "jwt"
        claims_file.write_text(json.dumps(claims), encoding="utf-8")
        subprocess.run(
            [
                "gcloud",
                "--quiet",
                "iam",
                "service-accounts",
                "sign-jwt",
                str(claims_file),
                str(jwt_file),
                f"--iam-account={account}",
                f"--project={project}",
            ],
            check=True,
            capture_output=True,
        )
        return {"Authorization": f"Bearer {jwt_file.read_text(encoding='utf-8').strip()}"}


class Api:
    """Same-origin + IAP JSON client with persistent session cookie jar."""

    def __init__(self, base_url: str = BASE_URL) -> None:
        self.base_url = base_url.rstrip("/")
        self.headers: dict[str, str] = {"Origin": self.base_url, **iap_headers()}
        self._jar = http.cookiejar.CookieJar()
        self._opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self._jar))
        self.bootstrap_if_needed()

    def bootstrap_if_needed(self) -> None:
        """Authenticate against tenant bootstrap when `TENANT_BOOTSTRAP_CODE` is supplied."""
        code = os.environ.get("VERIFY_BOOTSTRAP_CODE") or os.environ.get("TENANT_BOOTSTRAP_CODE")
        email = os.environ.get("VERIFY_ADMIN_EMAIL", "operator@customer.example.com")
        if not code:
            return
        self.json("POST", "/api/v1/tenant/bootstrap", {"email": email, "bootstrap_code": code})
        SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
        cookies = [{"name": c.name, "value": c.value} for c in self._jar]
        SESSION_FILE.write_text(
            json.dumps({"base_url": self.base_url, "cookies": cookies}),
            encoding="utf-8",
        )

    def json(self, method: str, path: str, body: Any = None, *, allow_404: bool = False) -> Any:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req_headers = {
            **self.headers,
            **({"Content-Type": "application/json"} if data is not None else {}),
        }
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=data,
            method=method,
            headers=req_headers,
        )
        try:
            with self._opener.open(request, timeout=30) as response:
                raw = response.read()
                return json.loads(raw.decode("utf-8")) if raw else None
        except urllib.error.HTTPError as err:
            if allow_404 and err.code == 404:
                return None
            detail = err.read().decode("utf-8", errors="replace")[:300]
            raise AssertionError(f"{method} {path}: {err.code} {detail}") from None


def sign_in_page(context: Any, *, controller_id: str | None = None) -> None:
    """Scope IAP headers strictly to `BASE_URL` and hydrate any saved tenant cookies."""
    cid = controller_id or ("tab-" + "a" * 32)
    context.add_init_script(
        f"window.sessionStorage.setItem('companion-pilot.controller-id.v1', {cid!r});"
    )
    if not LOCAL:
        canonical = urlsplit(BASE_URL)
        origin = (canonical.scheme, canonical.hostname, canonical.port or 443)

        def scope_authentication(route: Any) -> None:
            target = urlsplit(route.request.url)
            target_port = target.port or (443 if target.scheme == "https" else 80)
            if (target.scheme, target.hostname, target_port) == origin:
                route.continue_()
                return
            stripped = {
                key: value
                for key, value in route.request.all_headers().items()
                if key.lower() != "authorization"
            }
            route.continue_(headers=stripped)

        context.route("**/*", scope_authentication)

    try:
        saved = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = None
    if saved and saved.get("base_url") == BASE_URL:
        cookies = [
            {"name": c["name"], "value": c["value"], "url": BASE_URL}
            for c in saved.get("cookies", [])
        ]
        if cookies:
            context.add_cookies(cookies)


def ensure_presenter_session(api: Api) -> dict[str, Any]:
    """Open or reuse a presenter browser + controller session on `/api/demo/presenter`."""
    api.json("POST", "/api/demo/presenter/browser", {})
    session = api.json("POST", "/api/demo/presenter/session", {"controller_id": "verify-" + "b" * 28})
    return session or {}


def reset_presenter_call(api: Api) -> None:
    """End and reset any active presenter call so verification starts and finishes cleanly."""
    try:
        ensure_presenter_session(api)
        current = api.json("GET", "/api/demo/presenter/calls/current", allow_404=True)
    except AssertionError:
        return
    call = (current or {}).get("call") if isinstance(current, dict) else current
    if not isinstance(call, dict) or not call.get("call_id"):
        return
    call_id = call["call_id"]
    status = call.get("status")
    if status in {"starting", "active", "ringing"}:
        api.json("POST", f"/api/demo/presenter/calls/{call_id}/end", {})
    api.json("POST", f"/api/demo/presenter/calls/{call_id}/reset", {})


def trigger_paired_caller_offer(browser: Any, *, modality: str = "text") -> tuple[Any, Any]:
    """Open a separate Caller browser context on `/join.html` and ring the Agent seat."""
    caller_ctx = browser.new_context(
        viewport={"width": 1280, "height": 800},
        permissions=["microphone"],
        extra_http_headers=iap_headers(),
    )
    sign_in_page(caller_ctx, controller_id="caller-" + "c" * 26)
    caller_page = caller_ctx.new_page()
    caller_page.goto(f"{BASE_URL}/join.html", wait_until="domcontentloaded")
    caller_page.get_by_role("button", name="Join as Caller").click()
    btn_label = "Start voice call" if modality == "voice" else "Start text call"
    caller_page.wait_for_function(
        f"""() => {{
            const b = Array.from(document.querySelectorAll('button'))
              .find(el => el.textContent?.trim() === {btn_label!r});
            return Boolean(b && !b.disabled);
        }}""",
        timeout=30_000,
    )
    caller_page.get_by_role("button", name=btn_label).click()
    return caller_ctx, caller_page
