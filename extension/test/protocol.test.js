import test from "node:test";
import assert from "node:assert/strict";

import {
  createConfigMessage,
  float32ToPcm16,
  parseSpeechMessage,
  parseServerMessage,
} from "../shared/protocol.js";

test("config messages use the wire protocol language and speech fields", () => {
  assert.deepEqual(createConfigMessage("auto", "ja", "secret", true), {
    type: "start",
    source_language: "auto",
    target_language: "ja",
    access_token: "secret",
    speech_enabled: true,
  });
});

test("float32ToPcm16 clips and converts samples to little-endian PCM16", () => {
  const bytes = new Uint8Array(float32ToPcm16(new Float32Array([-2, -1, 0, 0.5, 1, 2])));
  const view = new DataView(bytes.buffer);

  assert.deepEqual(
    Array.from({ length: 6 }, (_, index) => view.getInt16(index * 2, true)),
    [-32768, -32768, 0, 16384, 32767, 32767],
  );
});

test("server messages accept partial and final captions only", () => {
  assert.deepEqual(parseServerMessage('{"type":"partial","text":"hello"}'), {
    type: "partial",
    source: "hello",
    translated: "",
  });
  assert.deepEqual(parseServerMessage('{"type":"final","caption_id":"caption-1","text":"hello","translation":"やあ"}'), {
    type: "final",
    captionId: "caption-1",
    source: "hello",
    translated: "やあ",
  });
  assert.deepEqual(parseServerMessage('{"type":"speech_cancelled","caption_id":"caption-1"}'), {
    type: "speech_cancelled",
    captionId: "caption-1",
  });
  assert.equal(parseServerMessage('{"type":"speech_cancelled"}'), null);
  assert.equal(parseServerMessage('{"type":"unknown"}'), null);
  assert.equal(parseServerMessage("not json"), null);
});

test("speech messages accept bounded WAV payloads only", () => {
  assert.deepEqual(
    parseSpeechMessage(
      '{"type":"speech","caption_id":"caption-1","audio_base64":"UklGRg==","mime_type":"audio/wav","speaker":"ずんだもん","duration_seconds":1.25}',
    ),
    {
      audioBase64: "UklGRg==",
      captionId: "caption-1",
      mimeType: "audio/wav",
      speaker: "ずんだもん",
      durationSeconds: 1.25,
    },
  );
  assert.equal(
    parseSpeechMessage('{"type":"speech","audio_base64":"UklGRg==","mime_type":"audio/wav","duration_seconds":1}'),
    null,
  );
  assert.equal(parseSpeechMessage('{"type":"speech","audio_base64":"@@@"}'), null);
  assert.equal(parseSpeechMessage('{"type":"final","audio_base64":"UklGRg=="}'), null);
});
