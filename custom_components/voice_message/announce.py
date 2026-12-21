"""Shared helpers: check speakers, store clips and announce them."""

from __future__ import annotations

from pathlib import Path

from homeassistant.core import Context, HomeAssistant

from .const import DOMAIN, FILENAME_RE, KEEP_FILES, SUPPORTED_DOMAINS


def check_entities(hass: HomeAssistant, entities: object) -> str | None:
    """Return an error message if the speaker list is not usable."""
    if (
        not isinstance(entities, list)
        or not entities
        or not all(isinstance(e, str) for e in entities)
    ):
        return "'entities' must be a non-empty list"
    for entity_id in entities:
        if entity_id.split(".")[0] not in SUPPORTED_DOMAINS:
            return f"{entity_id} is not an assist_satellite or media_player"
        if hass.states.get(entity_id) is None:
            return f"Unknown entity: {entity_id}"
    return None


def save_clip(storage: Path, filename: str, content: bytes) -> None:
    """Write a clip and drop old ones. Runs in the executor."""
    (storage / filename).write_bytes(content)
    clips = sorted(p for p in storage.iterdir() if FILENAME_RE.fullmatch(p.name))
    for old in clips[:-KEEP_FILES]:
        old.unlink(missing_ok=True)


async def async_announce(
    hass: HomeAssistant,
    filename: str,
    entities: list[str],
    preannounce: bool,
    context: Context,
) -> str:
    """Play a clip on every speaker and return its media id."""
    media_id = f"media-source://{DOMAIN}/{filename}"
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
        await hass.services.async_call(
            domain,
            service,
            service_data,
            target={"entity_id": entity_id},
            blocking=False,
            context=context,
        )
    return media_id
