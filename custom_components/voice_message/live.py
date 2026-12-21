"""Live streaming: play a message on the speakers while it is being recorded.

The card sends small audio chunks over Home Assistant's websocket. They are
collected in a LiveClip, which any number of speakers can read while it grows.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
from collections.abc import AsyncIterator, Callable
import logging
from pathlib import Path
import time
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from .announce import async_announce, check_entities, save_clip
from .const import (
    DATA_LIVE,
    DATA_STORAGE,
    DOMAIN,
    EXT_BY_MIME,
    LIVE_IDLE_TIMEOUT,
    MAX_LIVE_BYTES,
)

_LOGGER = logging.getLogger(__name__)


class LiveClip:
    """A recording that can be read while it is still growing."""

    def __init__(self, user_id: str, on_finish: Callable[[LiveClip], None]) -> None:
        """Start an empty clip. It ends by itself if chunks stop arriving."""
        self.user_id = user_id
        self.chunks: list[bytes] = []
        self.size = 0
        self.finished = False
        self._on_finish = on_finish
        self._loop = asyncio.get_running_loop()
        self._waiters: set[asyncio.Future[None]] = set()
        self._timeout = self._loop.call_later(LIVE_IDLE_TIMEOUT, self.finish)

    @callback
    def add(self, chunk: bytes) -> None:
        """Append a chunk and wake all readers."""
        self.chunks.append(chunk)
        self.size += len(chunk)
        self._timeout.cancel()
        self._timeout = self._loop.call_later(LIVE_IDLE_TIMEOUT, self.finish)
        self._wake()

    @callback
    def finish(self) -> None:
        """Mark the clip as complete. Safe to call more than once."""
        if self.finished:
            return
        self.finished = True
        self._timeout.cancel()
        self._wake()
        self._on_finish(self)

    @callback
    def _wake(self) -> None:
        for waiter in self._waiters:
            if not waiter.done():
                waiter.set_result(None)
        self._waiters.clear()

    async def read(self) -> AsyncIterator[bytes]:
        """Yield all chunks from the start, waiting for new ones until finished."""
        index = 0
        while True:
            while index < len(self.chunks):
                yield self.chunks[index]
                index += 1
            if self.finished:
                return
            waiter = self._loop.create_future()
            self._waiters.add(waiter)
            try:
                await waiter
            finally:
                self._waiters.discard(waiter)


@callback
def async_register_live(hass: HomeAssistant) -> None:
    """Register the websocket commands used by the card."""
    websocket_api.async_register_command(hass, ws_live_start)
    websocket_api.async_register_command(hass, ws_live_chunk)
    websocket_api.async_register_command(hass, ws_live_end)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/live_start",
        vol.Required("mime"): str,
        vol.Required("entities"): [str],
        vol.Optional("preannounce", default=True): bool,
    }
)
@websocket_api.async_response
async def ws_live_start(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Start a live message and begin playing it."""
    ext = EXT_BY_MIME.get(msg["mime"].split(";")[0].strip().lower())
    if ext is None:
        connection.send_error(
            msg["id"], "unsupported_type", f"Unsupported audio type: {msg['mime']}"
        )
        return
    if error := check_entities(hass, msg["entities"]):
        connection.send_error(msg["id"], "invalid_entities", error)
        return

    data = hass.data[DOMAIN]
    live: dict[str, LiveClip] = data[DATA_LIVE]
    storage: Path = data[DATA_STORAGE]
    filename = f"msg_{int(time.time() * 1000)}.{ext}"

    async def _store(clip: LiveClip) -> None:
        # Keep a copy for the media browser, then serve it from disk.
        try:
            if clip.size:
                await hass.async_add_executor_job(
                    save_clip, storage, filename, b"".join(clip.chunks)
                )
        except OSError:
            _LOGGER.exception("Could not save %s", filename)
        finally:
            live.pop(filename, None)

    @callback
    def _finished(clip: LiveClip) -> None:
        hass.async_create_task(_store(clip))

    live[filename] = LiveClip(connection.user.id, _finished)
    await async_announce(
        hass, filename, msg["entities"], msg["preannounce"], connection.context(msg)
    )
    connection.send_result(msg["id"], {"clip": filename})


@callback
def _get_clip(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> LiveClip | None:
    """Return the caller's own unfinished clip, or send an error."""
    clip: LiveClip | None = hass.data[DOMAIN][DATA_LIVE].get(msg["clip"])
    if clip is None or clip.finished or clip.user_id != connection.user.id:
        connection.send_error(msg["id"], "not_found", "The live message has ended")
        return None
    return clip


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/live_chunk",
        vol.Required("clip"): str,
        vol.Required("data"): str,
    }
)
@callback
def ws_live_chunk(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Add a base64 audio chunk to a live message."""
    if (clip := _get_clip(hass, connection, msg)) is None:
        return
    try:
        chunk = base64.b64decode(msg["data"], validate=True)
    except (binascii.Error, ValueError):
        connection.send_error(msg["id"], "invalid_data", "Chunk is not valid base64")
        return
    if clip.size + len(chunk) > MAX_LIVE_BYTES:
        clip.finish()
        connection.send_error(msg["id"], "too_large", "The message is too long")
        return
    clip.add(chunk)
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/live_end",
        vol.Required("clip"): str,
    }
)
@callback
def ws_live_end(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Finish a live message."""
    if (clip := _get_clip(hass, connection, msg)) is None:
        return
    clip.finish()
    connection.send_result(msg["id"])
