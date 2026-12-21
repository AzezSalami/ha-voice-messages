"""Voice Messages: push-to-talk announcements from the dashboard."""

from __future__ import annotations

import json
import logging
from pathlib import Path
import time

from aiohttp import web

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import HomeAssistantView, StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .announce import async_announce, check_entities, save_clip
from .const import (
    CARD_FILE,
    CARD_URL,
    CLIP_URL_BASE,
    DATA_LIVE,
    DATA_STORAGE,
    DOMAIN,
    EXT_BY_MIME,
    FILENAME_RE,
    MIME_BY_EXT,
    SEND_URL,
    STORAGE_DIR,
    VERSION,
)
from .live import LiveClip, async_register_live

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Voice Messages from a config entry."""
    # HTTP views and static paths cannot be unregistered, so only do this once
    # per Home Assistant run, even if the entry is reloaded.
    if DOMAIN not in hass.data:
        storage = Path(hass.config.path(STORAGE_DIR))
        await hass.async_add_executor_job(
            lambda: storage.mkdir(parents=True, exist_ok=True)
        )

        card_path = Path(__file__).parent / "frontend" / CARD_FILE
        await hass.http.async_register_static_paths(
            [StaticPathConfig(CARD_URL, str(card_path), False)]
        )
        # Loads the card on every dashboard, so no manual resource is needed.
        add_extra_js_url(hass, f"{CARD_URL}?v={VERSION}")

        live: dict[str, LiveClip] = {}
        hass.data[DOMAIN] = {DATA_STORAGE: storage, DATA_LIVE: live}
        hass.http.register_view(SendView(hass, storage))
        hass.http.register_view(ClipView(hass, storage, live))
        async_register_live(hass)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    return True


class SendView(HomeAssistantView):
    """Receive a finished recording and announce it on the chosen speakers."""

    url = SEND_URL
    name = f"api:{DOMAIN}:send"
    requires_auth = True

    def __init__(self, hass: HomeAssistant, storage: Path) -> None:
        self.hass = hass
        self.storage = storage

    async def post(self, request: web.Request) -> web.Response:
        """Handle an uploaded clip."""
        data = await request.post()

        upload = data.get("file")
        if not isinstance(upload, web.FileField):
            return self.json_message("Missing 'file'", 400)

        content_type = (upload.content_type or "").split(";")[0].strip().lower()
        ext = EXT_BY_MIME.get(content_type)
        if ext is None:
            return self.json_message(f"Unsupported audio type: {content_type}", 400)

        try:
            entities = json.loads(str(data.get("entities", "[]")))
        except ValueError:
            return self.json_message("'entities' must be a JSON list", 400)
        if error := check_entities(self.hass, entities):
            return self.json_message(error, 400)

        preannounce = str(data.get("preannounce", "true")).lower() == "true"

        filename = f"msg_{int(time.time() * 1000)}.{ext}"
        await self.hass.async_add_executor_job(
            lambda: save_clip(self.storage, filename, upload.file.read())
        )
        media_id = await async_announce(
            self.hass, filename, entities, preannounce, self.context(request)
        )

        _LOGGER.debug("Sent %s to %s", filename, entities)
        return self.json({"media_id": media_id})


class ClipView(HomeAssistantView):
    """Serve clips to speakers (via signed URLs), also while still recording."""

    url = CLIP_URL_BASE + "/{filename}"
    name = f"api:{DOMAIN}:clip"
    requires_auth = True

    def __init__(
        self, hass: HomeAssistant, storage: Path, live: dict[str, LiveClip]
    ) -> None:
        self.hass = hass
        self.storage = storage
        self.live = live

    async def get(self, request: web.Request, filename: str) -> web.StreamResponse:
        """Return a clip."""
        if not FILENAME_RE.fullmatch(filename):
            raise web.HTTPNotFound

        if (clip := self.live.get(filename)) is not None:
            response = web.StreamResponse(
                headers={
                    "Content-Type": MIME_BY_EXT[filename.rsplit(".", 1)[1]],
                    "Cache-Control": "no-store",
                }
            )
            await response.prepare(request)
            if request.method != "HEAD":
                async for chunk in clip.read():
                    await response.write(chunk)
            await response.write_eof()
            return response

        path = self.storage / filename
        if not await self.hass.async_add_executor_job(path.is_file):
            raise web.HTTPNotFound
        return web.FileResponse(path)
