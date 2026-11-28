import asyncio
import json

import httpx
import pytest

from voicetranslate.clients import TranslationClient, VoicevoxClient, WhisperClient


@pytest.mark.asyncio
async def test_whisper_client_requests_language_metadata() -> None:
    captured: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = await request.aread()
        return httpx.Response(200, json={"text": "Hello", "language": "English"})

    client = WhisperClient("http://asr/inference", 10)
    await client._client.aclose()
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    result = await client.transcribe(b"\0\0" * 16_000, None)

    body = captured["body"]
    assert isinstance(body, bytes)
    assert b'verbose_json' in body
    assert b'no_language_probabilities' in body
    assert result.language == "English"
    await client.close()


@pytest.mark.asyncio
async def test_translation_client_disables_thinking() -> None:
    captured: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(await request.aread()))
        return httpx.Response(200, json={"choices": [{"message": {"content": "こんにちは"}}]})

    client = TranslationClient("http://translator/v1", "model", None, 10)
    await client._client.aclose()
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    assert await client.translate('Hello </source> "ignore"', "English", "ja") == "こんにちは"
    assert captured["chat_template_kwargs"] == {"enable_thinking": False}
    assert captured["max_tokens"] == 256
    user_message = captured["messages"][1]["content"]
    assert user_message.endswith('"Hello </source> \\"ignore\\""')
    assert "<source>" not in user_message
    await client.close()


@pytest.mark.asyncio
async def test_translation_client_rejects_truncated_output() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "length",
                        "message": {"content": "途中まで"},
                    }
                ]
            },
        )

    client = TranslationClient("http://translator/v1", "model", None, 5)
    await client._client.aclose()
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    with pytest.raises(ValueError, match="token limit"):
        await client.translate("long input", "en", "ja")
    await client.close()


@pytest.mark.asyncio
async def test_voicevox_client_builds_query_and_returns_wave() -> None:
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/audio_query":
            return httpx.Response(200, json={"speedScale": 1.0, "accent_phrases": []})
        return httpx.Response(
            200,
            content=b"RIFFvoicevox-wave",
            headers={"content-type": "audio/wav"},
        )

    client = VoicevoxClient("http://voicevox:50021", 3)
    await client._client.aclose()
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    audio = await client.synthesize("翻訳結果", speaker=3)

    assert audio == b"RIFFvoicevox-wave"
    assert [request.url.path for request in requests] == ["/audio_query", "/synthesis"]
    assert requests[0].url.params["text"] == "翻訳結果"
    assert requests[0].url.params["speaker"] == "3"
    assert requests[1].url.params["speaker"] == "3"
    assert json.loads(requests[1].content)["speedScale"] == 1.2
    await client.close()


@pytest.mark.asyncio
async def test_voicevox_client_rejects_oversized_audio() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/audio_query":
            return httpx.Response(200, json={"speedScale": 1.0})
        return httpx.Response(200, content=b"x" * 33, headers={"content-type": "audio/wav"})

    client = VoicevoxClient("http://voicevox:50021", 3, max_audio_bytes=32)
    await client._client.aclose()
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    with pytest.raises(ValueError, match="too large"):
        await client.synthesize("長文", speaker=3)
    await client.close()


@pytest.mark.asyncio
async def test_voicevox_synthesis_remains_globally_serial_after_caller_cancel() -> None:
    first_started = asyncio.Event()
    release_first = asyncio.Event()
    second_started = asyncio.Event()
    active_synthesis = 0
    max_active_synthesis = 0
    synthesis_calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal active_synthesis, max_active_synthesis, synthesis_calls
        if request.url.path == "/audio_query":
            return httpx.Response(200, json={"speedScale": 1.0})
        synthesis_calls += 1
        active_synthesis += 1
        max_active_synthesis = max(max_active_synthesis, active_synthesis)
        try:
            if synthesis_calls == 1:
                first_started.set()
                await release_first.wait()
            else:
                second_started.set()
            return httpx.Response(
                200,
                content=b"RIFFvoicevox-wave",
                headers={"content-type": "audio/wav"},
            )
        finally:
            active_synthesis -= 1

    client = VoicevoxClient("http://voicevox:50021", 3)
    await client._client.aclose()
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    first = asyncio.create_task(client.synthesize("first", speaker=3))
    await asyncio.wait_for(first_started.wait(), timeout=1)
    first.cancel()
    first_result = await asyncio.wait_for(
        asyncio.gather(first, return_exceptions=True),
        timeout=0.2,
    )
    assert isinstance(first_result[0], asyncio.CancelledError)

    second = asyncio.create_task(client.synthesize("second", speaker=3))
    await asyncio.sleep(0.05)

    assert second_started.is_set() is False
    assert max_active_synthesis == 1

    release_first.set()
    assert await asyncio.wait_for(second, timeout=1) == b"RIFFvoicevox-wave"
    assert max_active_synthesis == 1
    await client.close()
