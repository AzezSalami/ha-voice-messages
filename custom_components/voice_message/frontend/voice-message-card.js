/*
 * voice-message-card — push-to-talk for Home Assistant dashboards.
 *
 * Part of the Voice Messages integration, which loads this card automatically.
 * Records from the browser mic and sends the clip to the integration, which
 * announces it on Voice PE / ESPHome speakers (assist_satellite.announce) or
 * any media_player (play_media, announce: true).
 *
 *   type: custom:voice-message-card
 *   entities:
 *     - assist_satellite.home_assistant_voice_xxxxxx
 *   name: Talk to the house      # optional
 *   preannounce: true            # optional, chime before the message
 *   max_seconds: 60              # optional, auto-send after this long
 *   live: false                  # optional, play while you talk when holding
 *
 * Tap once to record and tap again to send. Hold to talk and let go to send;
 * with "live: true", holding plays your voice on the speakers while you talk.
 */

const SEND_URL = "/api/voice_message/send";
const IDLE_HINT = "Hold to talk, or tap to start and tap again to send";
const NO_SPEAKER = "Choose a speaker in the card settings";
const SHORT_HINT = "Hold or tap to talk";
const LIVE_HINT = "Hold to talk live, or tap to record and tap again to send";
const LIVE_SHORT_HINT = "Hold: live, tap: record";
const HINTS = [IDLE_HINT, SHORT_HINT, LIVE_HINT, LIVE_SHORT_HINT];
const HOLD_MS = 350; // shorter presses count as a tap
const CHUNK_MS = 200; // how often audio is passed on during a live message

class VoiceMessageCard extends HTMLElement {
  setConfig(config) {
    const entities = config.entities || (config.entity ? [config.entity] : []);
    this._config = {
      name: "Voice message",
      preannounce: true,
      max_seconds: 60,
      live: false,
      ...config,
      entities,
    };
    this._config.max_seconds = Number(config.max_seconds) || 60;
    this._state = "idle"; // idle | starting | recording | sending
    this._render();
    if (!entities.length) {
      this._status.textContent = NO_SPEAKER;
      this._status.classList.add("error");
    }
  }

  set hass(hass) {
    this._hass = hass;
  }

  getCardSize() {
    return 2;
  }

  // Sizes offered by the Layout tab in sections dashboards.
  getGridOptions() {
    return { columns: 6, rows: 4, min_columns: 3, min_rows: 1 };
  }

  // Visual editor: Home Assistant builds the form from this schema.
  static getConfigForm() {
    const labels = {
      entities: "Speakers",
      name: "Title",
      preannounce: "Play a chime before the message",
      max_seconds: "Maximum length",
      live: "Talk live while holding the button",
    };
    const helpers = {
      entities: "Voice assistants or media players that play your message",
      max_seconds: "The message is sent automatically after this long",
      live: "Your voice plays while you talk. Tapping still records first and sends afterwards.",
    };
    return {
      schema: [
        {
          name: "entities",
          required: true,
          selector: {
            entity: { multiple: true, filter: [{ domain: ["assist_satellite", "media_player"] }] },
          },
        },
        { name: "name", selector: { text: {} } },
        { name: "preannounce", default: true, selector: { boolean: {} } },
        { name: "live", default: false, selector: { boolean: {} } },
        {
          name: "max_seconds",
          default: 60,
          selector: { number: { min: 5, max: 300, step: 5, mode: "box", unit_of_measurement: "s" } },
        },
      ],
      computeLabel: (field) => labels[field.name],
      computeHelper: (field) => helpers[field.name],
    };
  }

  static getStubConfig(hass) {
    const ids = Object.keys(hass?.states || {});
    const speaker =
      ids.find((id) => id.startsWith("assist_satellite.")) ||
      ids.find((id) => id.startsWith("media_player."));
    return {
      name: "Voice message",
      entities: speaker ? [speaker] : [],
      preannounce: true,
      max_seconds: 60,
    };
  }

  /* ---------- UI ---------- */

  _render() {
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; height: 100%; container-type: inline-size; }
        ha-card { height: 100%; box-sizing: border-box; padding: 12px; overflow: hidden;
          display: flex; flex-direction: column; align-items: center; justify-content: space-between; gap: 8px; }
        .header { width: 100%; flex: none; display: flex; align-items: center; justify-content: space-between; gap: 8px; }
        .title { font-size: 16px; line-height: 20px; font-weight: 500; color: var(--primary-text-color);
          min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        button.talk {
          flex: 1 1 96px; min-height: 44px; max-height: min(200px, calc(100cqw - 24px)); aspect-ratio: 1; box-sizing: border-box;
          padding: 0; border-radius: 50%; border: none; cursor: pointer;
          background: var(--primary-color); color: var(--text-primary-color, #fff);
          display: flex; align-items: center; justify-content: center;
          touch-action: none; user-select: none; -webkit-user-select: none; -webkit-touch-callout: none;
          transition: transform .15s ease, background .15s ease, box-shadow .15s ease;
        }
        button.talk svg { width: 46%; height: 46%; fill: currentColor; pointer-events: none; }
        button.talk.recording { background: var(--error-color, #db4437); transform: scale(1.08);
          box-shadow: 0 0 0 0 rgba(219,68,55,.5); animation: pulse 1.4s infinite; }
        button.talk.sending, button.talk.starting { opacity: .6; cursor: progress; }
        @keyframes pulse { 0% { box-shadow: 0 0 0 0 rgba(219,68,55,.5);} 70% { box-shadow: 0 0 0 18px rgba(219,68,55,0);} 100% { box-shadow: 0 0 0 0 rgba(219,68,55,0);} }
        .status { font-size: 14px; color: var(--secondary-text-color); line-height: 20px; min-height: 20px; text-align: center;
          flex: none; max-height: 50%; overflow-y: auto; }
        .status.error { color: var(--error-color, #db4437); }
        button.cancel { background: none; border: none; color: var(--secondary-text-color); cursor: pointer;
          flex: none; padding: 0; font-size: 13px; line-height: 20px; text-decoration: underline; visibility: hidden; }
        button.cancel.show { visibility: visible; }

        /* Compact layouts, chosen by _updateLayout() from the card's size. */
        /* mini: just the button */
        ha-card.mini { padding: 6px; justify-content: center; }
        ha-card.mini .header, ha-card.mini .status { display: none; }
        ha-card.mini button.talk { max-height: min(100%, calc(100cqw - 12px)); }
        /* row: one line, button on the left */
        ha-card.row { flex-direction: row; padding: 6px 12px 6px 6px; justify-content: flex-start; }
        ha-card.row button.talk { order: 0; flex: none; height: 44px; }
        ha-card.row .status { order: 1; flex: 1 1 0; min-width: 0; text-align: left;
          max-height: none; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        ha-card.row .header { order: 2; width: auto; }
        ha-card.row .title, ha-card.row button.cancel:not(.show) { display: none; }
        /* short: two rows, no title */
        ha-card.short { position: relative; padding: 8px; gap: 6px; }
        ha-card.short .title { display: none; }
        ha-card.short .header { position: absolute; top: 8px; right: 12px; width: auto; }
        ha-card.short .status { width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
      </style>
      <ha-card>
        <div class="header"><div class="title"></div><button class="cancel">Cancel</button></div>
        <button class="talk" aria-label="Hold to talk">
          <svg viewBox="0 0 24 24"><path d="M12 14a3 3 0 0 0 3-3V5a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3Zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-3.08A7 7 0 0 0 19 11h-2Z"/></svg>
        </button>
        <div class="status"></div>
      </ha-card>`;
    this.shadowRoot.querySelector(".title").textContent = this._config.name;
    this._btn = this.shadowRoot.querySelector("button.talk");
    this._status = this.shadowRoot.querySelector(".status");
    this._cancelBtn = this.shadowRoot.querySelector("button.cancel");
    this._card = this.shadowRoot.querySelector("ha-card");
    this._layout = "";
    this._status.textContent = this._hint();
    this._updateLayout();

    this._btn.addEventListener("pointerdown", (e) => this._onDown(e));
    this._btn.addEventListener("pointerup", (e) => this._onUp(e));
    this._btn.addEventListener("pointercancel", (e) => this._onUp(e));
    this._btn.addEventListener("contextmenu", (e) => e.preventDefault());
    this._cancelBtn.addEventListener("click", () => this._stop(false));
  }

  connectedCallback() {
    this._resize = this._resize || new ResizeObserver(() => this._updateLayout());
    this._resize.observe(this);
  }

  disconnectedCallback() {
    this._resize?.disconnect();
  }

  _updateLayout() {
    if (!this._card) return;
    const { width, height } = this.getBoundingClientRect();
    if (!width || !height) return;
    let layout = "";
    if (height < 150 && width < 160) layout = "mini";
    else if (height < 90) layout = "row";
    else if (height < 150) layout = "short";
    this._narrow = width < 200;
    this._layout = layout;
    this._card.className = layout;
    if (HINTS.includes(this._status.textContent)) this._status.textContent = this._hint();
  }

  _hint() {
    const small = this._layout || this._narrow;
    if (this._config.live) return small ? LIVE_SHORT_HINT : LIVE_HINT;
    return small ? SHORT_HINT : IDLE_HINT;
  }

  // Compact layouts hide or cut off the status text, so results also show as
  // Home Assistant's pop-up message.
  _toast(message) {
    this.dispatchEvent(
      new CustomEvent("hass-notification", { detail: { message }, bubbles: true, composed: true })
    );
  }

  _setState(state, msg, isError = false) {
    this._state = state;
    this._btn.className = `talk ${state}`;
    this._cancelBtn.classList.toggle("show", state === "recording");
    if (msg !== undefined) {
      this._status.textContent = msg;
      this._status.classList.toggle("error", isError);
      if (this._layout && state === "idle" && !HINTS.includes(msg)) this._toast(msg);
    }
  }

  /* ---------- press handling: hold-to-talk or tap-to-toggle ---------- */

  async _onDown(e) {
    e.preventDefault();
    try { this._btn.setPointerCapture(e.pointerId); } catch (_) {}
    if (this._state === "recording" && this._toggleMode) {
      this._stop(true); // second tap sends
      this._ignoreUp = true;
      return;
    }
    if (this._state !== "idle") return;
    if (!this._config.entities.length) {
      this._setState("idle", NO_SPEAKER, true);
      return;
    }
    this._pressAt = Date.now();
    this._released = false;
    this._toggleMode = false;
    this._ignoreUp = false;
    await this._start();
    // Released while the mic was still starting (e.g. permission prompt): treat as tap.
    if (this._state === "recording" && this._released) {
      this._toggleMode = true;
      this._setState("recording", "Recording… tap again to send");
    } else if (this._state === "recording" && this._config.live) {
      // Only go live once this is clearly a hold, so taps are never played live.
      this._holdTimer = setTimeout(() => {
        if (this._state === "recording" && !this._released) this._goLive();
      }, Math.max(0, HOLD_MS - (Date.now() - this._pressAt)));
    }
  }

  _onUp(e) {
    e.preventDefault();
    this._released = true;
    if (this._ignoreUp) { this._ignoreUp = false; return; }
    if (this._state !== "recording" || this._toggleMode) return;
    if (Date.now() - this._pressAt < HOLD_MS) {
      this._toggleMode = true; // short tap: keep recording until next tap
      this._setState("recording", "Recording… tap again to send");
    } else {
      this._stop(true); // released after holding: send
    }
  }

  /* ---------- recording ---------- */

  async _start() {
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      this._setState("idle", "The microphone needs HTTPS. Open Home Assistant over https:// (e.g. Nabu Casa or a local certificate).", true);
      return;
    }
    this._setState("starting", "Starting microphone…");
    try {
      this._stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
    } catch (err) {
      this._setState("idle", `Microphone blocked: ${err.message || err.name}`, true);
      return;
    }
    const mime = ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg;codecs=opus", "audio/webm"]
      .find((t) => window.MediaRecorder && MediaRecorder.isTypeSupported(t));
    try {
      this._rec = new MediaRecorder(this._stream, mime ? { mimeType: mime } : undefined);
    } catch (err) {
      this._releaseMic();
      this._setState("idle", `Recording not supported: ${err.message}`, true);
      return;
    }
    this._chunks = [];
    this._send = false;
    this._live = null;
    this._rec.ondataavailable = (ev) => {
      if (!ev.data || !ev.data.size) return;
      this._chunks.push(ev.data);
      this._pushLive(ev.data);
    };
    this._rec.onstop = () => this._finish();
    if (this._config.live) this._rec.start(CHUNK_MS);
    else this._rec.start();
    this._startedAt = Date.now();
    this._setState("recording", "Recording… 0:00");
    this._tick = setInterval(() => {
      const s = Math.floor((Date.now() - this._startedAt) / 1000);
      const label = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
      if (this._live) this._status.textContent = `Live… ${label}`;
      else if (this._layout || this._narrow) this._status.textContent = `Recording… ${label}`;
      else this._status.textContent = this._toggleMode
        ? `Recording… ${label}. Tap again to send`
        : `Recording… ${label}. Let go to send`;
      if (s >= this._config.max_seconds) this._stop(true);
    }, 250);
  }

  _stop(send) {
    if (this._state !== "recording") return;
    clearInterval(this._tick);
    clearTimeout(this._holdTimer);
    this._send = send;
    this._toggleMode = false;
    this._setState(send ? "sending" : "idle", send ? "Sending…" : "Cancelled");
    try { this._rec.stop(); } catch (_) { this._finish(); }
    this._releaseMic();
  }

  _releaseMic() {
    this._stream?.getTracks().forEach((t) => t.stop());
    this._stream = null;
  }

  /* ---------- live streaming ---------- */

  _goLive() {
    const type = (this._rec.mimeType || "audio/webm").split(";")[0];
    const live = { clip: null, error: null };
    this._live = live;
    this._cancelBtn.classList.remove("show"); // what was heard can't be taken back
    this._status.textContent = "Live…";
    // Everything goes through one promise chain, so chunks stay in order.
    live.queue = this._hass
      .callWS({
        type: "voice_message/live_start",
        mime: type,
        entities: this._config.entities,
        preannounce: this._config.preannounce !== false,
      })
      .then((res) => { live.clip = res.clip; })
      .catch((err) => { live.error = err; });
    this._chunks.forEach((chunk) => this._pushLive(chunk)); // recorded before going live
  }

  _pushLive(chunk) {
    const live = this._live;
    if (!live) return;
    live.queue = live.queue
      .then(async () => {
        if (live.error) return;
        const data = await toBase64(chunk);
        await this._hass.callWS({ type: "voice_message/live_chunk", clip: live.clip, data });
      })
      .catch((err) => { live.error = live.error || err; });
  }

  // Returns true if the message was played live, false if it never started.
  async _endLive() {
    const live = this._live;
    await live.queue;
    if (!live.clip) {
      console.warn("voice-message-card: live start failed, sending as a recording", live.error);
      return false;
    }
    if (live.error) throw live.error;
    await this._hass.callWS({ type: "voice_message/live_end", clip: live.clip });
    return true;
  }

  async _finish() {
    if (!this._send) return;
    const durationMs = Date.now() - this._startedAt;
    const type = (this._rec?.mimeType || "audio/webm").split(";")[0];
    const blob = new Blob(this._chunks, { type });
    if (!this._live && (durationMs < 600 || blob.size < 1000)) {
      this._setState("idle", "Too short, hold the button while you talk");
      return;
    }
    try {
      if (!this._live || !(await this._endLive())) await this._send_clip(blob, type);
      this._setState("idle", "Sent ✓");
      setTimeout(() => this._state === "idle" && this._setState("idle", this._hint()), 3000);
    } catch (err) {
      console.error("voice-message-card", err);
      this._setState("idle", `Failed: ${err.message || err}`, true);
    }
  }

  /* ---------- Home Assistant ---------- */

  async _send_clip(blob, type) {
    const ext = type.includes("mp4") ? "m4a" : type.includes("ogg") ? "ogg" : "webm";
    const form = new FormData();
    form.append("file", new File([blob], `message.${ext}`, { type }));
    form.append("entities", JSON.stringify(this._config.entities));
    form.append("preannounce", String(this._config.preannounce !== false));
    const res = await this._hass.fetchWithAuth(SEND_URL, { method: "POST", body: form });
    if (res.status === 404) {
      throw new Error("Voice Messages integration not set up (Settings → Devices & services)");
    }
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      throw new Error(body.message || `HTTP ${res.status}`);
    }
  }
}

async function toBase64(blob) {
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  }
  return btoa(binary);
}

if (!customElements.get("voice-message-card")) {
  customElements.define("voice-message-card", VoiceMessageCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "voice-message-card",
    name: "Voice message (push-to-talk)",
    description: "Record a message in the browser and announce it on Voice PE / media players.",
    preview: true,
  });
}
