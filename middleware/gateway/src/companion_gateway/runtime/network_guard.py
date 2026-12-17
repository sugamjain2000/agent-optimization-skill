"""Pure classification of whether a URL/hostname is safe to expose publicly.

REQ-H2: the failure this guards against is silent, not loud — a CES app (or a
Pub/Sub push subscription) configured with a loopback, private-network, or
placeholder hostname pushes and boots fine, and only shows up later as tool
calls that can never reach the service that will actually receive them. Two
independent call sites need the identical judgment call:

- ``demo-build/demo-example/03-build/live-companion/configure/tools-app/push.py`` refuses to render
  ``environment.json`` from an ``environments/<name>.json`` whose
  ``server_url`` fails this check (a standalone stdlib PEP 723 script that
  runs via ``uv run --no-project`` outside this package's install boundary,
  so it duplicates this logic rather than importing it — see that file's
  module docstring).
- ``companion_gateway.runtime.composition.compose_runtime`` calls
  ``describe_unsafe_public_endpoint`` directly on
  ``CONSOLE_COMPANION_TOOLS_AUDIENCE`` when companion tools are enabled and
  the deployment is not the local profile (``config.storage.mode !=
  "memory"``), and refuses to start naming the offending value.

Nothing here performs I/O or DNS resolution — every judgment is made from the
string alone, so it is trivially unit-testable and safe to call at import/boot
time.
"""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

# RFC 2606 reserves these for documentation and examples — never a real,
# reachable deployment target. A checked-in template/example environment file
# should use one of these so it is refused rather than accidentally pushed.
_RESERVED_DOCUMENTATION_HOSTS = frozenset(
    {"example.com", "example.net", "example.org", "example.invalid"}
)
_RESERVED_DOCUMENTATION_SUFFIXES = tuple(f".{host}" for host in _RESERVED_DOCUMENTATION_HOSTS)
_RESERVED_DOCUMENTATION_TLDS = (".example", ".invalid", ".test")


def _split_scheme_and_host(value: str) -> tuple[str, str | None]:
    """Return (scheme, hostname) without requiring a scheme to be present.

    ``CONSOLE_COMPANION_TOOLS_AUDIENCE`` is sometimes a bare hostname (CES
    echoes back whatever literal string it was configured with — see
    ``companion_gateway.companion_tools.models.CompanionToolsConfiguration``), while a
    ``push.py`` environment file's ``server_url`` is always a full URL. Both
    shapes go through the same parse here so one function judges both.
    """

    if "://" in value:
        parsed = urlsplit(value)
        return parsed.scheme, parsed.hostname
    # Bare host[:port][/path] — no scheme was given at all.
    host = value.split("/", 1)[0].split(":", 1)[0].strip("[]")
    return "", (host or None)


def describe_unsafe_public_endpoint(value: str) -> str | None:
    """Return why ``value`` is unsafe as a publicly reachable endpoint.

    Returns ``None`` when the value is an ``https://`` URL (or bare hostname
    treated the same way) whose host is neither loopback, private-network,
    a ``.local`` mDNS name, nor an RFC 2606 reserved/documentation domain.
    Every refusal reason names the offending value's host so a fail-loud
    caller can print exactly what was wrong.
    """

    stripped = value.strip()
    if not stripped:
        return "empty value"

    scheme, host = _split_scheme_and_host(stripped)
    if scheme != "https":
        return f"scheme is not https ({scheme or 'none — bare hostname or non-URL value'}): {value!r}"
    if not host:
        return f"no host present: {value!r}"

    host_l = host.lower().rstrip(".")

    if host_l == "localhost" or host_l.endswith(".local"):
        return f"loopback/local-network hostname: {host}"

    if host_l in _RESERVED_DOCUMENTATION_HOSTS or host_l.endswith(_RESERVED_DOCUMENTATION_SUFFIXES):
        return f"reserved documentation domain (RFC 2606), never a real endpoint: {host}"
    if host_l.endswith(_RESERVED_DOCUMENTATION_TLDS):
        return f"reserved documentation TLD (RFC 2606), never a real endpoint: {host}"

    try:
        address = ipaddress.ip_address(host_l)
    except ValueError:
        address = None
    if address is not None:
        if address.is_loopback:
            return f"loopback address: {host}"
        if address.is_private:
            return f"private-network address: {host}"

    return None
