"""Process-local media runtime dependencies."""

from __future__ import annotations

from functools import lru_cache

from companion_gateway.media.registry import MediaSessionRegistry


@lru_cache(maxsize=1)
def get_media_registry() -> MediaSessionRegistry:
    """Return the single media registry owned by this service instance."""
    return MediaSessionRegistry()
