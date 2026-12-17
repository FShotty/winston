"""Knowing when something Winston started is now playing sound, so she doesn't talk over it."""
from __future__ import annotations

import asyncio
import re
import sys
import time

# Addresses that start a video, song or stream as soon as they open.
_MEDIA_URL = re.compile(
    r"(youtube\.com/(watch|shorts/|live/)|youtu\.be/|music\.youtube\.com/(watch|playlist)|"
    r"open\.spotify\.com/|^spotify:|music\.apple\.com/|soundcloud\.com/[^/?#]+/[^/?#]+|"
    r"netflix\.com/watch|twitch\.tv/[^/?#]+|vimeo\.com/\d|primevideo\.com/|disneyplus\.com/.*(video|play)|"
    r"hulu\.com/watch|max\.com/video|tidal\.com/|deezer\.com/|pandora\.com/)",
    re.IGNORECASE,
)


def starts_playback(target: str) -> bool:
    """True if opening this address will most likely start a video or song playing."""
    return bool(_MEDIA_URL.search(target or ""))


_cache = (0.0, None)


def playing() -> bool | None:
    """Is any app playing media right now, as Windows sees it (the media controls in the volume
    flyout, which browsers report YouTube and Spotify to)? None when this can't be told: on a Mac,
    or without the winrt packages. Cached for a moment, since it's asked before each sentence."""
    global _cache
    when, value = _cache
    if time.monotonic() - when < 0.8:
        return value
    value = _ask_windows() if sys.platform == "win32" else None
    _cache = (time.monotonic(), value)
    return value


def _ask_windows() -> bool | None:
    try:
        from winrt.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionManager as Manager,
            GlobalSystemMediaTransportControlsSessionPlaybackStatus as Status,
        )
    except Exception:
        return None

    async def query() -> bool:
        manager = await Manager.request_async()
        return any(s.get_playback_info().playback_status == Status.PLAYING for s in manager.get_sessions())

    try:
        return asyncio.run(asyncio.wait_for(query(), timeout=1.5))
    except Exception:
        return None
