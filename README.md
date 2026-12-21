# Voice Messages for Home Assistant

Push-to-talk from your dashboard. Hold a button, say something, let go, and it plays on your Home Assistant Voice PE (or any speaker) as an announcement. No text-to-speech needed.

- Hold the button to talk and let go to send, or tap to start and tap again to send.
- Optional live mode: while you hold the button, your voice plays on the speaker as you talk. Tapping still records first and sends afterwards.
- Plays a chime first and turns music down while the message plays.
- Works with `assist_satellite` entities (Voice PE, ESPHome voice devices) and any `media_player`.
- Send to one speaker or several at once.
- Works for every user, not only admins.
- Keeps the last 10 messages in `/config/voice_messages`. You can replay them under **Media → Voice messages**.

## Install

### HACS

1. Open HACS, click **⋮ → Custom repositories**, add `https://github.com/AzezSalami/ha-voice-messages`, and pick the type **Integration**.
2. Search for **Voice Messages**, download it, and restart Home Assistant.
3. Go to **Settings → Devices & services → Add integration → Voice Messages**.

### Manual

Copy `custom_components/voice_message` into `/config/custom_components/`, restart, then add the integration as in step 3.

## Add the card

Edit a dashboard, click **Add card**, and pick **Voice message (push-to-talk)**. The integration loads the card for you, so there is no resource to add. Or use YAML:

```yaml
type: custom:voice-message-card
name: Talk to the house
entities:
  - assist_satellite.home_assistant_voice_xxxxxx
preannounce: true   # chime before the message
max_seconds: 60     # sends automatically after this long
live: false         # true: holding the button plays your voice while you talk
```

## Live mode

Turn on **Talk live while holding the button** in the card settings (or set `live: true`).

- There is a short delay, because Home Assistant converts the audio and the speaker buffers it.
- A live message can't be cancelled, because people have already heard it. Tap instead of holding if you want to be able to cancel.
- Use it from another room. Near the speaker, the microphone picks up your own delayed voice.

## Requirements

- Home Assistant 2025.3 or newer.
- **HTTPS.** Browsers only allow the microphone on secure pages. Use Nabu Casa, a local SSL certificate, or a reverse proxy. Over plain `http://` the card shows an error.

## How it works

The card records with the browser's `MediaRecorder` and sends the clip to `/api/voice_message/send`. The integration saves the clip, makes it available as `media-source://voice_message/<file>`, and calls `assist_satellite.announce` or `media_player.play_media` (with `announce: true`). Home Assistant gives the speaker a signed URL, and the ESPHome integration converts the audio into a format the speaker can play.

In live mode, the card sends small pieces of audio over Home Assistant's websocket, and the same URL serves the recording while it is still growing.
