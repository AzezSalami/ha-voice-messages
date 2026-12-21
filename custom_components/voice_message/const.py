"""Constants for Voice Messages."""

from __future__ import annotations

import re

DOMAIN = "voice_message"
VERSION = "1.1.0"

# Where recorded clips are kept, relative to the config directory.
STORAGE_DIR = "voice_messages"
# How many recent clips to keep on disk.
KEEP_FILES = 10

# Keys in hass.data[DOMAIN].
DATA_STORAGE = "storage"
DATA_LIVE = "live"

# A live message ends by itself when no audio arrives for this many seconds.
LIVE_IDLE_TIMEOUT = 10
MAX_LIVE_BYTES = 16 * 1024 * 1024

CARD_FILE = "voice-message-card.js"
CARD_URL = f"/{DOMAIN}/{CARD_FILE}"

SEND_URL = f"/api/{DOMAIN}/send"
CLIP_URL_BASE = f"/api/{DOMAIN}/clip"

# Browser upload content type -> file extension.
EXT_BY_MIME = {
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/mp4": "m4a",
    "audio/x-m4a": "m4a",
    "audio/aac": "m4a",
    "audio/mpeg": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
}
MIME_BY_EXT = {
    "webm": "audio/webm",
    "ogg": "audio/ogg",
    "m4a": "audio/mp4",
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
}

FILENAME_RE = re.compile(r"msg_\d+\.(webm|ogg|m4a|mp3|wav)")

SUPPORTED_DOMAINS = ("assist_satellite", "media_player")
