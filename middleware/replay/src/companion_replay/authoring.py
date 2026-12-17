"""Optional structural author checks; runtime never reads narrative prose."""

import re
from dataclasses import replace

from companion_replay.models import ClickThru
from companion_replay.package import (
    AuthoredSource,
    LibraryManifest,
    ReplayConfig,
    ReplayConfigurationError,
    ReplayManifest,
    _pack_path,
    read_pack_file,
)

# The existing EXEC heading grammar, retained instead of introducing a second
# prose format during the upstream port.
_STORY_BEAT_HEADING = re.compile(r"^## Beat \d+ — (.+)$", re.MULTILINE)


def story_beat_titles(markdown: str) -> list[str]:
    return [title.strip() for title in _STORY_BEAT_HEADING.findall(markdown)]


def check_story(config: ReplayConfig) -> int:
    if config.library is not None and config.pack is None:
        path = config.library.resolve()
        library_manifest = LibraryManifest.model_validate_json(read_pack_file(path.parent, path.name))
        return sum(
            check_story(replace(config, library=None, pack=_pack_path(path.parent, relative)))
            for relative in library_manifest.packs
        )
    if config.pack is None:
        raise ReplayConfigurationError("story check requires an explicit pack")
    root = config.pack.resolve()
    manifest = ReplayManifest.model_validate_json(read_pack_file(root, "manifest.json"))
    if not isinstance(manifest.source, AuthoredSource):
        raise ReplayConfigurationError("story check requires an authored pack")
    frames = ClickThru.model_validate_json(read_pack_file(root, manifest.source.frames))
    if manifest.source.story is not None:
        markdown = read_pack_file(root, manifest.source.story).decode("utf-8")
        if story_beat_titles(markdown) != [beat.title for beat in frames.beats]:
            raise ReplayConfigurationError(
                "source.story: Beat headings must match source.frames titles in order"
            )
    used = {
        reference
        for beat in frames.beats
        for reference in (beat.cites, beat.guidance.cites if beat.guidance else None)
        if reference is not None
    }
    if set(frames.sources) != used:
        raise ReplayConfigurationError(
            f"{manifest.source.frames}.sources: declared sources must be referenced by the story frames"
        )
    return len(frames.beats)
