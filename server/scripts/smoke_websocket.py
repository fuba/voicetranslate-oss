import asyncio
import base64
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

import websockets


async def main() -> None:
    public_base_url = os.environ["PUBLIC_BASE_URL"].rstrip("/")
    public_url = urlsplit(public_base_url)
    if public_url.scheme != "https" or not public_url.netloc:
        raise RuntimeError("PUBLIC_BASE_URL must be a canonical HTTPS origin")
    websocket_url = f"wss://{public_url.netloc}/ws"
    websocket_origin = os.environ.get(
        "ALLOWED_WEBSOCKET_ORIGIN", public_base_url
    ).rstrip("/")
    token = Path("/run/secrets/access-token").read_text(encoding="utf-8").strip()
    pcm = Path("/test/audio.pcm").read_bytes()
    events: list[dict] = []
    speech_elapsed_seconds: float | None = None

    async with websockets.connect(
        websocket_url,
        origin=websocket_origin,
        max_size=6 * 1024 * 1024,
    ) as websocket:
        await websocket.send(
            json.dumps(
                {
                    "type": "start",
                    "source_language": "en",
                    "target_language": "ja",
                    "access_token": token,
                    "speech_enabled": True,
                }
            )
        )
        ready = json.loads(await asyncio.wait_for(websocket.recv(), timeout=5))
        if ready.get("type") != "ready":
            raise RuntimeError(f"Gateway did not become ready: {ready}")
        audio_started_at = asyncio.get_running_loop().time()

        async def receive_events() -> None:
            nonlocal speech_elapsed_seconds
            while True:
                event = json.loads(await websocket.recv())
                events.append(event)
                if event.get("type") == "speech":
                    speech_elapsed_seconds = (
                        asyncio.get_running_loop().time() - audio_started_at
                    )
                    return

        receiver = asyncio.create_task(receive_events())
        for offset in range(0, len(pcm), 3200):
            await websocket.send(pcm[offset : offset + 3200])
            await asyncio.sleep(0.1)
        await asyncio.wait_for(receiver, timeout=20)

    translated_partials = [
        event
        for event in events
        if event.get("type") == "partial"
        and event.get("translation")
        and event["translation"] != event.get("text")
    ]
    finals = [
        event
        for event in events
        if event.get("type") == "final" and event.get("translation")
    ]
    if not translated_partials:
        raise RuntimeError(f"No translated partial caption received: {events}")
    if not finals:
        raise RuntimeError(f"No translated final caption received: {events}")
    speeches = [event for event in events if event.get("type") == "speech"]
    if not speeches:
        raise RuntimeError(f"No synthesized speech received: {events}")
    speech = speeches[-1]
    matching_final = next(
        (event for event in finals if event.get("caption_id") == speech.get("caption_id")),
        None,
    )
    if matching_final is None:
        raise RuntimeError("Synthesized speech does not reference a received final caption")
    audio = base64.b64decode(speech.get("audio_base64", ""), validate=True)
    if not audio.startswith(b"RIFF") or speech.get("mime_type") != "audio/wav":
        raise RuntimeError("Synthesized speech is not a WAV file")
    speech_summary = {
        "speaker": speech.get("speaker"),
        "caption_id": speech.get("caption_id"),
        "duration_seconds": speech.get("duration_seconds"),
        "audio_bytes": len(audio),
        "received_after_seconds": round(speech_elapsed_seconds or 0, 3),
    }
    print(
        json.dumps(
            {
                "partial": translated_partials[-1],
                "final": finals[-1],
                "speech": speech_summary,
            },
            ensure_ascii=False,
        )
    )


asyncio.run(main())
