# VoiceTranslate Chrome extension

This is a Manifest V3 extension for Chrome 116+ that captures the current tab's
audio, sends it as PCM16 to a local translation service, and plays compact
subtitles together with VOICEVOX translation audio. Confirmed subtitles keep the
latest three lines left-aligned at the bottom, while older lines are shown
semi-transparent on a single line. Subtitles that are waiting for audio are kept
even when off-screen, and once playback starts they are given highest priority
within the three slots.

## Loading

1. Open `chrome://extensions`
2. Enable Developer mode
3. In "Load unpacked", select this `extension` directory
4. Open the extension popup on a tab that is playing audio, then start captioning

You must start it while the target tab is selected. Chrome internal pages and
the Chrome Web Store cannot be captured.

## WebSocket protocol

On connection, send a JSON configuration message first, then binary frames of
16 kHz mono signed PCM16 little-endian audio.

```json
{"type":"start","source_language":"auto","target_language":"ja","access_token":"...","speech_enabled":true}
```

The server returns the following JSON text frames:

```json
{"type":"partial","text":"Hello","translation":"こんにちは","stable_text":"","unstable_text":"Hello","source_language":"english","target_language":"ja"}
{"type":"final","caption_id":"caption-1","text":"Hello world","translation":"こんにちは、世界","source_language":"english","target_language":"ja"}
{"type":"speech","caption_id":"caption-1","audio_base64":"...","mime_type":"audio/wav","speaker":"ずんだもん","duration_seconds":2.4}
{"type":"speech_cancelled","caption_id":"caption-1"}
```

`speech_cancelled` clears subtitle retention when queued audio is replaced by a
new utterance, or when synthesis fails or times out.

If translated audio builds up in the queue, playback speed is increased to 1.1x,
1.2x, and up to 1.3x depending on the wait time. Pitch correction remains
enabled in the browser during acceleration so the original vocal pitch is
preserved. The queue holds at most four items; if the system cannot keep up,
older unplayed audio is discarded first.

Audio credit: VOICEVOX:ずんだもん

## Test

```sh
npm test
```
