"""Media source for recorded voice messages (media-source://voice_message/<file>)."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components.media_player import MediaClass
from homeassistant.components.media_source import (
    BrowseMediaSource,
    MediaSource,
    MediaSourceItem,
    PlayMedia,
    Unresolvable,
)
from homeassistant.core import HomeAssistant

from .const import CLIP_URL_BASE, DOMAIN, FILENAME_RE, MIME_BY_EXT, STORAGE_DIR


async def async_get_media_source(hass: HomeAssistant) -> MediaSource:
    """Set up the voice message media source."""
    return VoiceMessageSource(hass)


class VoiceMessageSource(MediaSource):
    """Expose stored clips so speakers can play them."""

    name = "Voice messages"

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(DOMAIN)
        self.hass = hass
        self.storage = Path(hass.config.path(STORAGE_DIR))

    async def async_resolve_media(self, item: MediaSourceItem) -> PlayMedia:
        """Turn a media-source id into a playable URL."""
        filename = item.identifier
        if not filename or not FILENAME_RE.fullmatch(filename):
            raise Unresolvable(f"Unknown voice message: {filename}")
        mime = MIME_BY_EXT[filename.rsplit(".", 1)[1]]
        # Home Assistant signs this relative URL before handing it to the speaker.
        return PlayMedia(f"{CLIP_URL_BASE}/{filename}", mime)

    async def async_browse_media(self, item: MediaSourceItem) -> BrowseMediaSource:
        """List recent clips in the media browser."""
        files = await self.hass.async_add_executor_job(self._list)
        return BrowseMediaSource(
            domain=DOMAIN,
            identifier=None,
            media_class=MediaClass.DIRECTORY,
            media_content_type="",
            title=self.name,
            can_play=False,
            can_expand=True,
            children_media_class=MediaClass.MUSIC,
            children=[
                BrowseMediaSource(
                    domain=DOMAIN,
                    identifier=name,
                    media_class=MediaClass.MUSIC,
                    media_content_type=MIME_BY_EXT[name.rsplit(".", 1)[1]],
                    title=name,
                    can_play=True,
                    can_expand=False,
                )
                for name in files
            ],
        )

    def _list(self) -> list[str]:
        if not self.storage.is_dir():
            return []
        return sorted(
            (p.name for p in self.storage.iterdir() if FILENAME_RE.fullmatch(p.name)),
            reverse=True,
        )
