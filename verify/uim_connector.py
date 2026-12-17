# /// script
# requires-python = ">=3.13"
# dependencies = []
# ///
"""Kit UIM connector suite: standby mount, bind swap, unbind return.

Verifies: `@gecx/companion-kit/uim` Google UI Modules connector contract —
the CDN module mounts on the standby conversation, switches when a call binds
via `active-conversation-selected`, and returns to standby on unbind, driven
by the kit's fixture notifier and Socket.IO server.
Why: the connector's socket lifecycle and Google UI Modules custom elements exist
only in a real browser; kit unit tests stub that boundary.
Needs: `npm ci --prefix middleware/client/testing/uim` and pinned Node (`.node-version`).
Run: uv run verify/uim_connector.py
Pass: exits 0; Playwright report written to middleware/client/testing/uim/results/report.json.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT / "middleware" / "client" / "testing" / "uim"
NODE_VERSION = (ROOT / ".node-version").read_text(encoding="utf-8").strip()


def main() -> int:
    if not (SUITE / "node_modules").is_dir():
        sys.exit(
            "middleware/client/testing/uim/node_modules is missing; "
            "run `npm ci --prefix middleware/client/testing/uim` first."
        )
    cmd = ["npx", "playwright", "test"]
    if shutil.which("fnm"):
        cmd = ["fnm", "exec", "--using", NODE_VERSION, *cmd]
    return subprocess.run(cmd, cwd=SUITE, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
