"""Voice Messages: push-to-talk announcements from the dashboard."""

from __future__ import annotations

import json
import logging
from pathlib import Path
import shutil
import time
from typing import IO

from aiohttp import web

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import HomeAssistantView, StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import (
    CARD_FILE,
    CARD_URL,
    CLIP_URL_BASE,
    DOMAIN,
    EXT_BY_MIME,
    FILENAME_RE,
    KEEP_FILES,
    SEND_URL,
    STORAGE_DIR,
    SUPPORTED_DOMAINS,
    VERSION,
)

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

        hass.http.register_view(SendView(hass, storage))
        hass.http.register_view(ClipView(hass, storage))
        hass.data[DOMAIN] = storage

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    return True


class SendView(HomeAssistantView):
    """Receive a recording and announce it on the chosen speakers."""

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
        if (
            not isinstance(entities, list)
            or not entities
            or not all(isinstance(e, str) for e in entities)
        ):
            return self.json_message("'entities' must be a non-empty list", 400)
        for entity_id in entities:
            if entity_id.split(".")[0] not in SUPPORTED_DOMAINS:
                return self.json_message(
                    f"{entity_id} is not an assist_satellite or media_player", 400
                )
            if self.hass.states.get(entity_id) is None:
                return self.json_message(f"Unknown entity: {entity_id}", 400)

        preannounce = str(data.get("preannounce", "true")).lower() == "true"

        filename = f"msg_{int(time.time() * 1000)}.{ext}"
        await self.hass.async_add_executor_job(self._save, upload.file, filename)
        media_id = f"media-source://{DOMAIN}/{filename}"

        context = self.context(request)
        for entity_id in entities:
            if entity_id.startswith("assist_satellite."):
                domain, service = "assist_satellite", "announce"
                service_data = {"media_id": media_id, "preannounce": preannounce}
            else:
                domain, service = "media_player", "play_media"
                service_data = {
                    "media_content_id": media_id,
                    "media_content_type": "music",
                    "announce": True,
                }
            # Not blocking: announce waits until playback ends.
            await self.hass.services.async_call(
                domain,
                service,
                service_data,
                target={"entity_id": entity_id},
                blocking=False,
                context=context,
            )

        _LOGGER.debug("Sent %s to %s", filename, entities)
        return self.json({"media_id": media_id})

    def _save(self, src: IO[bytes], filename: str) -> None:
        """Write the clip and drop old ones."""
        with (self.storage / filename).open("wb") as out:
            shutil.copyfileobj(src, out)
        clips = sorted(
            p for p in self.storage.iterdir() if FILENAME_RE.fullmatch(p.name)
        )
        for old in clips[:-KEEP_FILES]:
            old.unlink(missing_ok=True)


class ClipView(HomeAssistantView):
    """Serve stored clips to speakers (via signed URLs)."""

    url = CLIP_URL_BASE + "/{filename}"
    name = f"api:{DOMAIN}:clip"
    requires_auth = True

    def __init__(self, hass: HomeAssistant, storage: Path) -> None:
        self.hass = hass
        self.storage = storage

    async def get(self, request: web.Request, filename: str) -> web.StreamResponse:
        """Return a clip."""
        if not FILENAME_RE.fullmatch(filename):
            raise web.HTTPNotFound
        path = self.storage / filename
        if not await self.hass.async_add_executor_job(path.is_file):
            raise web.HTTPNotFound
        return web.FileResponse(path)
