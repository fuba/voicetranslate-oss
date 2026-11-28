# VoiceTranslate server

FastAPI gateway for browser-tab PCM audio, `whisper.cpp` transcription, a local
OpenAI-compatible translation model, and VOICEVOX. Audio is buffered in memory
and is never written to disk.

## WebSocket protocol

The complete integration contract, event schemas, close codes, retry behavior,
and a working Python client are documented in
[`docs/api.md`](../docs/api.md).

Connect to `/ws` with an allowed `Origin`, and first send:

```json
{"type":"start","source_language":"auto","target_language":"ja","access_token":"...","speech_enabled":true}
```

Wait for `ready`, then send signed little-endian PCM16 binary frames at 16 kHz,
mono. The server emits `ready`, `partial`, `final`, `speech`,
`speech_cancelled`, and `error` JSON events. The default deployment processes
one authenticated audio session at a time.

## Configuration

- `WHISPER_URL` (default `http://whisper:8080/inference`)
- `TRANSLATION_BASE_URL` (default `http://translator:8080/v1`)
- `TRANSLATION_MODEL` (default `local-translation`)
- `TRANSLATION_API_KEY` (optional)
- `VOICEVOX_URL` (default `http://voicevox:50021`)
- `VOICEVOX_ZUNDAMON_SPEAKER` (default `3`, Zundamon normal)
- `VOICEVOX_SPEED_SCALE` (default `1.2`)
- `SPEECH_TIMEOUT_SECONDS` (default `60`)
- `MAX_SPEECH_AUDIO_BYTES` (default `4194304`)
- `ACCESS_TOKEN` or `ACCESS_TOKEN_FILE` (one is required)
- `PUBLIC_BASE_URL` (required canonical HTTPS origin)
- `ALLOWED_WEBSOCKET_ORIGIN` (optional; defaults to `PUBLIC_BASE_URL`)
- `START_TIMEOUT_SECONDS` (default `5`)
- `MAX_CONNECTIONS` (default `8`)
- `MAX_SESSIONS` (default `1`)
- `MAX_AUDIO_FRAME_BYTES` (default `65536`)
- `AUDIO_RATE_BURST_SECONDS` (default `10`)
- `AUDIO_RATE_MULTIPLIER` (default `2`)
- `INFERENCE_INTERVAL_SECONDS` (default `0.8`)
- `MIN_INFERENCE_SECONDS` (default `0.5`)
- `SILENCE_SECONDS` (default `0.45`)
- `VAD_RMS_THRESHOLD` (default `0.012`)
- `MAX_UTTERANCE_SECONDS` (default `4`)
- `CHUNK_OVERLAP_SECONDS` (default `0.2`)
- `PRE_ROLL_SECONDS` (default `0.4`)
- `UPSTREAM_TIMEOUT_SECONDS` (default `60`)
- `PARTIAL_TRANSLATION_TIMEOUT_SECONDS` (default `1.5`)
- `FINAL_TRANSLATION_TIMEOUT_SECONDS` (default `8`)
- `MAX_SPEECH_LAG_SECONDS` (default `8`)
- `AUDIO_QUEUE_MAX_FRAMES` (default `512`)
