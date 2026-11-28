# VoiceTranslate API Integration Guide

This document defines the wire protocol and operational contract for using VoiceTranslate from intranet applications other than the Chrome extension. The API consists of a WebSocket API for streaming audio continuously and a small set of HTTP endpoints for liveness checks and related operations.

## System Overview

VoiceTranslate is a system that transcribes and translates live or prerecorded audio inside the intranet, then returns interim captions, final captions, and, when needed, Japanese speech synthesis output in real time. The client sends 16 kHz mono PCM audio to the WebSocket, and the server performs the following steps in order:

1. Detects speech segments and splits them into short utterance units
2. Transcribes the utterance with Whisper and detects the input language
3. Translates the transcription into the specified language with a local LLM
4. Returns the source and translated text as `partial` events during speech, and as `final` events when the utterance is committed
5. If Japanese speech is requested, synthesizes a Zundamon WAV with VOICEVOX and returns it as a `speech` event

The standard Chrome extension is the finished client that uses this API. It handles Chrome tab audio capture, PCM conversion, WebSocket connection, subtitle overlay, and playback of translated speech. Other intranet applications can implement the same WebSocket contract and embed VoiceTranslate into meeting captions, video players, monitoring terminals, or recording conversion workflows.

The gateway does not provide audio input devices, subtitle UI, or an audio player. External applications are responsible for audio capture and resampling, event presentation and storage, WAV playback, and reconnect logic after disconnects.

## System Architecture

```text
Chrome extension / intranet application
  |  HTTPS/WSS
  v
TLS reverse proxy
  |  TLS termination, {{PUBLIC_HOST}}
  v
FastAPI gateway :8765
  |  Authentication, Origin checks, rate limiting, VAD, utterance management, event delivery
  |
  +--> whisper.cpp ASR
  |      large-v3-turbo-q5_0 / Vulkan
  |
  +--> llama.cpp translator
  |      Agents-A1-4B Q8_0
  |
  +--> VOICEVOX Engine
         Zundamon (normal, speaker ID 3) / CPU
```

The inference services are reachable only from the gateway on the Docker internal network and are not exposed directly to clients. The formal entry point from external applications is the WebSocket and HTTP endpoints behind the reverse proxy.

| Component | Responsibility |
| --- | --- |
| Chrome extension | Standard client that captures Chrome tab audio, converts it to 16 kHz PCM, displays subtitles, and plays translated WAV audio |
| External application | Sends audio as an API client and displays, plays, or integrates received events according to its use case |
| TLS reverse proxy | Terminates HTTPS/WSS for `{{PUBLIC_HOST}}` and forwards to the gateway |
| gateway | Performs WebSocket authentication, concurrency control, VAD, utterance splitting, inference service calls, and event generation |
| ASR | Uses `whisper.cpp` with `large-v3-turbo-q5_0` for speech recognition and language detection |
| translator | Uses `Agents-A1-4B Q8_0` on `llama.cpp` to translate recognized text into the requested language |
| VOICEVOX | Converts Japanese translations into Zundamon WAV. Used only when `speech_enabled: true` and the target language is Japanese |
| model-init | Downloads the Whisper model to the host `models/` directory on first startup |
| translation-model-init | Restores the revision-pinned Agents-A1-4B GGUF into a dedicated Compose volume when missing or corrupt, and publishes it only after SHA-256 verification |

## How a Single Utterance Is Processed

After connection and authentication, the client continuously sends PCM in roughly 100 ms chunks. The gateway uses RMS-based VAD to detect speech onset and silence, and re-transcribes the audio so far every 0.8 seconds by default while speech is ongoing. The result is translated and returned as `partial` for interim output that may still change.

When there is 0.45 seconds of silence, or when speech reaches 4 seconds, the unit is finalized and returned as `final`. When a 4-second split occurs, 0.2 seconds of audio is overlapped before and after the boundary, and duplicated recognized text is removed to reduce missing boundary words. If speech synthesis is enabled, a `speech` event with the same `caption_id` as the `final` event arrives later. Even if VOICEVOX is slow, subtitles and the next speech recognition pass continue without waiting for synthesis to finish. Stale or replaced audio is reported through `speech_cancelled`.

```text
PCM frames
  -> VAD / rolling utterance buffer
  -> Whisper transcription
  -> LLM translation
  -> partial ... partial ... final
                              |
                              +-> VOICEVOX -> speech
                                  or speech_cancelled
```

## Execution Location and Data Handling

Speech recognition, translation, and speech synthesis all run as Docker services on the Compose host, and no inference content is sent to external cloud APIs. Incoming PCM, transcriptions, translations, and synthesized WAV data are processed in gateway memory, and the service itself does not persist files. If the client stores subtitles or WAV files, the storage location, retention period, and access control must be designed by the integrating application.

The API is intended for use inside LAN/Tailscale. TLS, a shared token, and Origin checks exist, but this is not a multi-tenant authentication platform for direct internet exposure. The current default is one shared token, one allowed Web Origin, and one concurrent processing session.

## Connection Endpoints

| Purpose | URL | Authentication |
| --- | --- | --- |
| Speech recognition, translation, speech synthesis | `{{PUBLIC_WEBSOCKET_URL}}` | Origin check + shared token in the start message |
| gateway liveness | `{{PUBLIC_BASE_URL}}/healthz` | None |
| Landing page | `{{PUBLIC_BASE_URL}}/` | None |
| This API integration guide | `{{PUBLIC_BASE_URL}}/guide/api` | None |
| Licensing guide | `{{PUBLIC_BASE_URL}}/guide/licensing` | None |
| Chrome extension ZIP | `{{PUBLIC_BASE_URL}}/downloads/voicetranslate-extension.zip` | None |

Use `{{PUBLIC_WEBSOCKET_URL}}` through the TLS terminator. By default the gateway is exposed only on the host `127.0.0.1:8765`, and the application rejects direct `ws://` connections because they would expose the token and audio in plaintext. The ASR, translation, and VOICEVOX services listen only on the Docker internal network and are not APIs that clients can access directly.

## Minimum Connection Sequence

1. Receive a 32- to 256-character access token from an administrator through a secure channel.
2. Connect to `{{PUBLIC_WEBSOCKET_URL}}` with the allowed `Origin`.
3. Within 5 seconds of connecting, send a `start` JSON object as the first text frame.
4. After receiving `ready`, send 16 kHz, mono, signed PCM16 little-endian as binary frames.
5. Receive `partial`, `final`, and, if applicable, `speech` asynchronously.
6. Close the WebSocket cleanly when finished. For prerecorded audio, send trailing silence and wait for `final` before closing.

```json
{
  "type": "start",
  "source_language": "auto",
  "target_language": "ja",
  "access_token": "shared token of at least 32 characters",
  "speech_enabled": true
}
```

## Authentication and Origin

The access token is not placed in an HTTP header or URL query string; it is included in the first `start` message. In the current Compose setup, `./bin/start` generates a 64-character random hexadecimal string in `secrets/access-token` on first startup, and the gateway reads it as a Docker secret at launch. Do not embed the token in logs, URLs, repositories, or public JavaScript in the browser.

The WebSocket `Origin` header is required. The default allowed values are one of the following:

- Exact match with `{{ALLOWED_WEBSOCKET_ORIGIN}}`
- A `chrome-extension://<extension-id>` Origin with a valid 32-character extension ID

Server-to-server clients in Python, Node.js, Go, and similar environments should also set the Origin explicitly in their connection library. Non-browser clients can set Origin arbitrarily, so the real authentication boundary is the access token.

Other intranet web applications running in the browser cannot arbitrarily change Origin. If they must connect directly from a different Origin, you need to change `ALLOWED_WEBSOCKET_ORIGIN` on the gateway to that application’s Origin and restart it. The current configuration accepts only a single Origin. In Compose, `.env` variable `ALLOWED_WEBSOCKET_ORIGIN` is passed to the gateway, and if omitted it defaults to the same Origin as `PUBLIC_BASE_URL`.

The HTTP API does not have CORS configured. Using `fetch` from a browser on another Origin is outside the current contract. Use server-to-server HTTP, same-Origin, or a reverse proxy path.

### Token Rotation

The gateway reads the token at startup, so the gateway must be restarted after updating the file.

```sh
umask 077
openssl rand -hex 32 > secrets/access-token.next
mv secrets/access-token.next secrets/access-token
docker compose up --detach --force-recreate gateway
```

Because the existing container’s file bind mount may continue to point at the old inode, recreate the container rather than using a plain `restart`. After recreation, verify that `./bin/smoke` succeeds with the new token and that any existing client using the old token receives an `authentication` error. There is no grace period for rotation; the old token becomes invalid immediately after recreation. Stop or update all consuming applications first, then switch.

## `start` Message

Send this as the first text frame within 5 seconds of the connection being accepted. Unknown fields are rejected.

| Field | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `type` | string | yes | none | Must be `start` |
| `source_language` | string | no | `auto` | `auto` or a language code |
| `target_language` | string | yes | none | A concrete language code. `auto` is not allowed |
| `access_token` | string | yes | none | 32 to 256 characters |
| `speech_enabled` | boolean | no | `false` | Requests VOICEVOX speech output for Japanese translations |

Language codes follow the form `en`, `ja`, or `zh-CN`. They are restricted by the regular expression `^[a-z]{2,3}(?:-[A-Za-z]{2,8})?$`. Even when `speech_enabled: true`, the current implementation generates audio only when `target_language` is `ja` and the translation succeeds.

When authentication and session reservation succeed, the gateway returns `ready`:

```json
{
  "type": "ready",
  "sample_rate": 16000,
  "channels": 1,
  "format": "pcm_s16le"
}
```

Clients should not hard-code these values; verify that the `ready` contract is compatible before beginning audio transmission.

## Audio Input

After `ready`, only binary frames can be sent from the client. Each frame must be raw PCM without a header, in the following format:

- Sample rate: 16,000 Hz
- Channels: mono
- Sample format: signed 16-bit little-endian
- 1 sample: 2 bytes
- Recommended frame size: 3,200 bytes (100 ms)
- Maximum frame size: 65,536 bytes (default configuration)

Odd-byte frames are rejected because they cut a 16-bit sample in half. Text frames such as JSON cannot be sent after `start`. There is no control message, flush, or end-of-stream message in the current protocol.

### Send Rate

For both live audio and prerecorded audio, it is recommended to send 100 ms chunks in real time at roughly 100 ms intervals. The gateway uses frame arrival time when deciding silence intervals. Bulk-sending a recording can change utterance boundaries and may also hit the rate limit.

The default cumulative rate limit is an initial burst of 10 seconds, followed by traffic equivalent to 2x real time. The formula is:

```text
allowed_bytes = 16000 samples/s × 2 bytes × (10 seconds + elapsed_seconds × 2)
```

If the limit is exceeded, the client receives `error` and then is disconnected with close code 1008.

### Conversion of Prerecorded Files

Example of converting an arbitrary input to raw PCM:

```sh
ffmpeg -i input.wav -ac 1 -ar 16000 -f s16le audio.pcm
```

At the end of the file, send at least silence longer than the current `SILENCE_SECONDS` value (0.45 seconds by default), and then close the connection after receiving the corresponding `final`. If the client disconnects immediately after audio transmission, the session may end before unfinalized speech is processed and the last caption may not be received. In practice, adding 0.6 seconds or more of silence is safe.

### Conversion of Live Input

If the input device sample rate is 48 kHz, stereo, float32, or similar, resample it on the client side to 16 kHz, mono, PCM16. For a browser implementation reference, the production conversion logic is in `extension/offscreen/pcm-worklet.js` and `extension/shared/protocol.js`.

## Server Events

All server events are JSON text frames. Audio transmission and event reception proceed concurrently, so clients should separate the send loop from the receive loop. To prepare for future field additions, ignore unknown fields and log unknown `type` values while continuing processing.

### `partial`

Interim recognition and translation during an utterance. It is updated multiple times for the same utterance, and its content may change in subsequent events.

```json
{
  "type": "partial",
  "text": "Hello wor",
  "translation": "こんにちは、世",
  "stable_text": "Hello",
  "unstable_text": " wor",
  "source_language": "en",
  "target_language": "ja"
}
```

| Field | Type | Description |
| --- | --- | --- |
| `text` | string | Current full transcription |
| `translation` | string or null | Interim translation. Null if translation failed or timed out |
| `stable_text` | string | Prefix that has remained consistent across consecutive hypotheses |
| `unstable_text` | string | Trailing portion that may still change |
| `source_language` | string or null | Detected or specified input language |
| `target_language` | string | Requested translation target language |

Use interim results for UI overwrite display only. Do not use them for persistent storage or final processing.

### `final`

The committed unit when there has been 0.45 seconds of silence or when continuous speech reaches 4 seconds. Long continuous speech is split into multiple `final` events.

```json
{
  "type": "final",
  "caption_id": "caption-1",
  "text": "Hello world.",
  "translation": "こんにちは、世界。",
  "source_language": "en",
  "target_language": "ja"
}
```

`translation` is null if translation fails. `caption_id` is assigned only to final captions that requested speech synthesis; otherwise it is null. IDs are assigned monotonically from `caption-1` within each WebSocket session, but numbering restarts after reconnect. If the ID must be persisted, combine `caption_id` with an identifier for that session.

### `speech`

WAV synthesized from the Japanese translation of `final` by VOICEVOX: Zundamon. It arrives after the caption is finalized.

```json
{
  "type": "speech",
  "caption_id": "caption-1",
  "audio_base64": "UklGRg...",
  "mime_type": "audio/wav",
  "speaker": "ずんだもん",
  "duration_seconds": 2.4
}
```

Use `caption_id` to link it to the corresponding `final`. The result of Base64-decoding `audio_base64` is the WAV payload itself. Synthesized audio is at most 4 MiB, and Base64 encoding increases it to about 5.34 MiB, so the WebSocket library receive limit should be at least 6 MiB. Show the audio credit as `VOICEVOX:ずんだもん`, and verify the VOICEVOX and Zundamon voice-source terms of use before using it.

### `speech_cancelled`

```json
{
  "type": "speech_cancelled",
  "caption_id": "caption-1"
}
```

Indicates that the corresponding audio will not arrive later. It is sent when the server’s waiting slot is replaced by a newer utterance, when synthesis fails, or when the audio becomes stale more than 8 seconds after caption finalization. The 8-second lag check is performed before synthesis starts and after it completes; it is not a timer that interrupts already-started VOICEVOX processing at the 8-second mark. As a result, if synthesis is slow, `speech_cancelled` may arrive almost up to the 60-second VOICEVOX timeout later. The client should clear the subtitle’s “waiting for audio” state and cancel any playback reservation.

### `error`

```json
{
  "type": "error",
  "stage": "translation",
  "message": "Translation service is unavailable"
}
```

| `stage` | Meaning | Connection behavior |
| --- | --- | --- |
| `start` | The `start` JSON is invalid or did not arrive within 5 seconds | Terminate with 1008 |
| `authentication` | Token mismatch | Terminate with 1008 |
| `capacity` | Processing sessions are full | Terminate with 1013 |
| `protocol` | A text frame was sent after `start` | Terminate with 1003 |
| `audio` | Odd byte count, frame size limit, or rate limit violation | Terminate with 1003, 1009, or 1008 |
| `transcription` | ASR is unavailable | Keep the connection and attempt subsequent processing |
| `translation` | Translation is unavailable or timed out | Keep the connection open. Translation may become null |
| `speech` | VOICEVOX is unavailable, timed out, or produced an invalid WAV | Keep the connection open, and then send `speech_cancelled` |

Use `stage` for error display and retry decisions. Do not rely on string matching against `message`.

## WebSocket Handshake and Close Code

The gateway validates the secure scheme, canonical host and port, Origin, and total connection capacity before `websocket.accept()`. A failure at this stage rejects the WebSocket Upgrade with HTTP 403 rather than a close frame. In Python `websockets`, this appears as `InvalidStatus`. Check the full WebSocket URL and Origin before treating a 403 as temporary capacity pressure.

| Wire result | Main reason | Recommended action |
| --- | --- | --- |
| HTTP 403 handshake rejection | Insecure scheme, noncanonical host or port, missing or mismatched Origin, or maximum connection excess | Verify the URL scheme, host, port, and Origin. Back off only if all are correct |
| 1000 | Normal termination | Reconnect only when needed |
| 1003 | Invalid frame type, PCM sample mismatch | Do not retry until the client implementation is fixed |
| 1008 | Authentication, start, or rate limit violation | Do not retry until the configuration or send pattern is fixed |
| 1009 | PCM frame too large | Reduce frame size and reconnect |
| 1013 | Post-authentication processing session limit | Retry with exponential backoff and jitter |
| 1006, etc. | Network or proxy disconnect | Back off and reconnect as a new session |

Session state, `caption_id`, and interim recognition are not preserved across reconnects. Automatically resending unconfirmed audio can create duplicate captions, so the integrating application must define its own resend range and deduplication policy.

## Minimal Python Client Example (One Utterance)

This example sends an `audio.pcm` file containing a single utterance shorter than 3 seconds and without 0.45 seconds or more of silence in the middle, in real time, and receives the final caption and optional synthesized audio in memory. `audio.pcm` must be 16 kHz, mono, PCM16 little-endian. The example is limited to a short single utterance because the current protocol has no explicit flush or end response.

```python
import asyncio
import base64
import json
import os
from pathlib import Path

import websockets


WSS_URL = os.environ.get(
    "VOICETRANSLATE_URL",
    "{{PUBLIC_WEBSOCKET_URL}}",
)
ORIGIN = os.environ.get(
    "VOICETRANSLATE_ORIGIN",
    "{{ALLOWED_WEBSOCKET_ORIGIN}}",
)
TOKEN_FILE = Path(os.environ["VOICETRANSLATE_TOKEN_FILE"])
TOKEN = TOKEN_FILE.read_text(encoding="utf-8").strip()


async def run() -> dict:
    final_received = asyncio.Event()
    speech_finished = asyncio.Event()
    speech_enabled = True
    expected_caption_id = None
    result = {}

    async with websockets.connect(
        WSS_URL,
        origin=ORIGIN,
        max_size=6 * 1024 * 1024,
        open_timeout=10,
    ) as websocket:
        await websocket.send(json.dumps({
            "type": "start",
            "source_language": "auto",
            "target_language": "ja",
            "access_token": TOKEN,
            "speech_enabled": speech_enabled,
        }))

        ready = json.loads(await asyncio.wait_for(websocket.recv(), timeout=5))
        expected_ready = {
            "type": "ready",
            "sample_rate": 16000,
            "channels": 1,
            "format": "pcm_s16le",
        }
        if any(ready.get(key) != value for key, value in expected_ready.items()):
            raise RuntimeError(f"Unexpected handshake: {ready}")

        async def receive_events() -> None:
            nonlocal expected_caption_id
            async for raw_message in websocket:
                event = json.loads(raw_message)
                event_type = event.get("type")

                if event_type == "partial":
                    result["partial"] = event
                elif event_type == "final":
                    result["final"] = event
                    expected_caption_id = event.get("caption_id")
                    final_received.set()
                    if expected_caption_id is None:
                        speech_finished.set()
                elif event_type == "speech":
                    if event.get("caption_id") == expected_caption_id:
                        audio = base64.b64decode(event["audio_base64"], validate=True)
                        result["speech_wav"] = audio
                        speech_finished.set()
                elif event_type == "speech_cancelled":
                    if event.get("caption_id") == expected_caption_id:
                        speech_finished.set()
                elif event_type == "error":
                    result.setdefault("errors", []).append(event)
                else:
                    result.setdefault("unknown_events", []).append(event)

        receiver = asyncio.create_task(receive_events())
        try:
            pcm = Path("audio.pcm").read_bytes()
            if len(pcm) % 2:
                raise ValueError("audio.pcm must contain complete 16-bit samples")
            if len(pcm) > 16000 * 2 * 3:
                raise ValueError("this one-utterance example accepts at most 3 seconds")

            for offset in range(0, len(pcm), 3200):
                await websocket.send(pcm[offset:offset + 3200])
                await asyncio.sleep(0.1)

            # Send 0.6 seconds of silence so the final utterance is committed.
            silence = bytes(16000 * 2 * 6 // 10)
            for offset in range(0, len(silence), 3200):
                await websocket.send(silence[offset:offset + 3200])
                await asyncio.sleep(0.1)

            # ASR (60s) and final translation (8s) can run sequentially.
            await asyncio.wait_for(final_received.wait(), timeout=75)
            if speech_enabled:
                # An in-flight VOICEVOX request may take up to 60 seconds.
                await asyncio.wait_for(speech_finished.wait(), timeout=65)
            return result
        finally:
            receiver.cancel()
            await asyncio.gather(receiver, return_exceptions=True)


asyncio.run(run())
```

Example invocation:

```sh
export VOICETRANSLATE_TOKEN_FILE="/run/secrets/voicetranslate-token"
python client.py
```

Do not place the token value itself on the command line or in an `export` statement, because it can remain in the process list, environment, or shell history. Pass only the path to the file stored by a secret manager with mode 0600.

This example does not save subtitles or WAV data to logs or disk. If persistence is required, define the permissions, destination, retention, and deletion behavior in the integrating application, and do not emit raw transcription or translation text into production logs.

For continuous streams, keep the WebSocket open and run sending and receiving as independent long-lived tasks. Use `partial` to update the current display, append `final` to history, and keep a per-ID map for `final` events with `caption_id` until the corresponding `speech` or `speech_cancelled` arrives. When batch-processing prerecorded files longer than 4 seconds, split them into short utterances, send silence at the end of each utterance, wait for the corresponding `final`, and then continue. The current API does not provide a single event that marks completion of the entire batch.

## Browser Application Integration

For browser integration, the recommended approach is a relay pattern in which an authenticated backend connects to VoiceTranslate, rather than passing the shared token to the browser. The current token is shared by all applications and is long-lived; if it leaks in the browser, the credentials for all clients must be rotated.

If you must connect directly from the browser, the `WebSocket` API automatically sets Origin and JavaScript cannot modify it. Set the application delivery Origin to `ALLOWED_WEBSOCKET_ORIGIN`, or proxy it through the same Origin under the default allowed Origin. Retrieve the token only at runtime from authenticated backend code and keep it in memory; do not store it in `localStorage`, `sessionStorage`, IndexedDB, or the Cache API. Strong CSP, pinned dependency scripts, and output escaping are also required. Before broad browser rollout, implementing per-app or short-lived credentials on the API side is recommended.

In browsers, it is recommended to separate the following work from the main thread:

- Capture audio with `AudioWorklet` and convert it to 16 kHz mono
- Perform PCM16 conversion and WebSocket transmission in a Worker or equivalent long-lived offscreen context
- Overwrite the current display with `partial` and move `final` into history
- Associate captions and audio by `caption_id`
- Clear the subtitle audio-wait state when WAV playback ends, is canceled, or the connection drops

The following references contain the implemented logic:

- `extension/offscreen/pcm-worklet.js`: Audio capture
- `extension/shared/protocol.js`: PCM16 conversion and event validation
- `extension/offscreen/offscreen.js`: Connection, send/receive, and audio playback queue
- `extension/shared/caption-state.js`: Caption/audio correlation state

## Capacity, Latency, and Retry

The current production-like setup accepts up to 8 WebSocket connections. An Upgrade beyond the total connection count is rejected with HTTP 403. The number of sessions that can actually perform audio processing is 1 concurrently, and the second authenticated session receives a `capacity` error with close code 1013.

| Item | Default |
| --- | --- |
| Max WebSocket connections | 8 |
| Max processing sessions | 1 |
| start wait time | 5 seconds |
| partial inference interval | 0.8 seconds |
| partial translation timeout | 1.5 seconds |
| final translation timeout | 8 seconds |
| Silence required for utterance finalization | 0.45 seconds |
| Max utterance unit | 4 seconds |
| Utterance boundary overlap | 0.2 seconds |
| VOICEVOX HTTP timeout | 60 seconds |
| Maximum allowed audio lag | 8 seconds |
| Server audio wait queue | Latest 1 item |

When multiple applications share the service, each client should treat 1013 as normal congestion and retry with exponential backoff plus random jitter. For HTTP 403, verify the Origin setting first, and if it is correct, back off as a temporary total connection excess. Authentication, start schema, and PCM format errors are not fixed by retrying, so automatic retries should stop.

`MAX_SESSIONS` can be increased up to 8 in the configuration, but the translation model remains `parallel=1`, and VOICEVOX synthesis is serialized across all sessions. Raising the number alone does not preserve the same latency characteristics. Prepare load testing, GPU/CPU/RAM monitoring, and client-side congestion handling before changing it.

## Health Checks and Monitoring

```sh
curl -fsS {{PUBLIC_BASE_URL}}/healthz
```

Expected normal response:

```json
{"status":"ok"}
```

`/healthz` reports only gateway process liveness and does not probe ASR, translation, or VOICEVOX. For full readiness and periodic connectivity verification, use `./bin/smoke` with real audio. During Compose startup, the gateway waits until ASR `/`, translator `/health`, and VOICEVOX `/version` are healthy before starting.

Verification commands:

```sh
docker compose ps
docker compose logs -f gateway asr translator voicevox
./bin/smoke
```

`./bin/smoke` uses the actual WSS endpoint, the shared token, and synthesized PCM, and verifies `partial`, `final`, `speech`, WAV output, and `caption_id` correlation. Because the service allows only one concurrent session, it is normal for this command to fail with 1013 when the service is already in use.

## HTTP Endpoint Notes

Any HTTP response other than `/healthz` becomes 421 if its authority does not match the configured public hostname and port. On the standard HTTPS port this is `{{PUBLIC_HOST}}`; a configured nonstandard port must also be present and must match. If the effective request scheme supplied by a trusted proxy is not `https` on the public path, the service redirects to HTTPS with 308. Only `/healthz` with Host `localhost` or `127.0.0.1` may be used over plain HTTP for Compose healthchecks.

The Chrome extension ZIP contains only the fixed files required for execution and is distributed with `Cache-Control: no-store`. API integration clients do not need the ZIP.

## Operational Settings

These are the main gateway environment variables that directly affect API behavior. The validation range is governed by `server/src/voicetranslate/settings.py`.

| Environment variable | Default | Purpose |
| --- | --- | --- |
| `ACCESS_TOKEN` / `ACCESS_TOKEN_FILE` | required | Shared token value or file |
| `PUBLIC_BASE_URL` | required | Canonical public HTTPS Origin used as the basis for Host, WSS, and extension configuration generation |
| `ALLOWED_WEBSOCKET_ORIGIN` | `PUBLIC_BASE_URL` | Single allowed Web Origin |
| `START_TIMEOUT_SECONDS` | `5` | Wait time for the `start` message |
| `MAX_CONNECTIONS` | `8` | Connection limit |
| `MAX_SESSIONS` | `1` | Concurrent processing session limit |
| `MAX_AUDIO_FRAME_BYTES` | `65536` | PCM binary frame limit |
| `AUDIO_RATE_BURST_SECONDS` | `10` | Initial burst for rate limiting |
| `AUDIO_RATE_MULTIPLIER` | `2` | Ongoing send-rate multiplier |
| `AUDIO_QUEUE_MAX_FRAMES` | `512` | Receive queue limit |
| `INFERENCE_INTERVAL_SECONDS` | `0.8` | Partial inference interval |
| `MIN_INFERENCE_SECONDS` | `0.5` | Minimum audio needed for partial inference |
| `SILENCE_SECONDS` | `0.45` | Silence required to finalize speech |
| `VAD_RMS_THRESHOLD` | `0.012` | RMS VAD threshold |
| `MAX_UTTERANCE_SECONDS` | `4` | Maximum length of one finalized unit |
| `PRE_ROLL_SECONDS` | `0.4` | Audio retained before speech onset |
| `CHUNK_OVERLAP_SECONDS` | `0.2` | Overlap when splitting long utterances |
| `UPSTREAM_TIMEOUT_SECONDS` | `60` | ASR and translation HTTP client timeout |
| `PARTIAL_TRANSLATION_TIMEOUT_SECONDS` | `1.5` | Interim translation timeout |
| `FINAL_TRANSLATION_TIMEOUT_SECONDS` | `8` | Final translation timeout |
| `SPEECH_TIMEOUT_SECONDS` | `60` | VOICEVOX synthesis timeout |
| `MAX_SPEECH_LAG_SECONDS` | `8` | Threshold for discarding stale synthesized audio |
| `MAX_SPEECH_AUDIO_BYTES` | `4194304` | WAV size limit |
| `VOICEVOX_ZUNDAMON_SPEAKER` | `3` | Speaker ID for Zundamon normal voice |
| `VOICEVOX_SPEED_SCALE` | `1.2` | Synthesis speaking rate |

If you change a variable that the current Compose file does not pass explicitly to the gateway, add it to a Compose override or to `gateway.environment` in `compose.yml`, then recreate the container.

## Security and Data Handling

- Audio, transcriptions, translations, and synthesized WAV files are processed in memory, and the application does not persist them to disk.
- The gateway binds to `127.0.0.1:8765` by default. If a reverse proxy runs on another host, bind only to the required interface and restrict `8765/tcp` to the proxy with a network ACL.
- Do not expose `8765/tcp` directly to the internet or to untrusted networks.
- The token is shared, not per application. A leak affects every user, so manage it with a secret manager.
- If the integrating application stores subtitles or WAV files, that application is responsible for storage location, retention, and access control.
- Applications that use speech synthesis must comply with the terms and credit requirements for VOICEVOX and the Zundamon voice source.

## Integration Checklist

- [ ] Verify the WSS certificate
- [ ] Set Origin explicitly and make it match the allowed value on the gateway side
- [ ] Inject the token as a secret and do not expose it in URLs or logs
- [ ] Validate `ready` before sending PCM
- [ ] Ensure PCM is 16 kHz, mono, signed 16-bit little-endian
- [ ] Send audio in real time at about 3,200 bytes per 100 ms
- [ ] Process sending and receiving concurrently
- [ ] Distinguish `partial` from `final`
- [ ] Correlate `final`, `speech`, and `speech_cancelled` by `caption_id`
- [ ] Set the WebSocket receive limit to at least 6 MiB
- [ ] Separate retry policy for HTTP 403 handshake rejections from 1003/1008/1009/1013
- [ ] Decide how to handle post-disconnect audio resend and deduplication
- [ ] Do not mistake `/healthz` for full readiness
- [ ] Handle the single-session concurrency limit in the integrating application
- [ ] Confirm the credit and usage terms for VOICEVOX:ずんだもん
