"""Surface composition metas for the standalone Replay page.

The same ``gecx:*`` registry the gateway stamps for the live console — same
contract, independent implementation, so the vendored replay unit carries the
whole primitive downstream without importing gateway code (spec:
uim-connector-transport). Values come from the typed ``ReplaySurface``
config, so the stamped strings are always safe literals.
"""

from __future__ import annotations

import re

from companion_replay.package import ReplaySurface

_HEAD_OPEN = re.compile(r"<head[^>]*>")


def replay_surface_metas(surface: ReplaySurface) -> dict[str, str]:
    """The ``gecx:*`` tags the replay page carries, in stamped order."""

    return {
        "gecx:composers": surface.composers,
        "gecx:transport": surface.transport,
        "gecx:seating": surface.seating,
        "gecx:companion-ui": surface.companion_ui,
    }


def stamp_surface_metas(html: str, metas: dict[str, str]) -> str:
    """Insert the metas immediately inside ``<head>``; a page without one is unchanged."""

    match = _HEAD_OPEN.search(html)
    if match is None:
        return html
    tags = "".join(f'<meta name="{name}" content="{value}">' for name, value in metas.items())
    return html[: match.end()] + "\n    " + tags + html[match.end() :]
