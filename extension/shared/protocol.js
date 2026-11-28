export const DEFAULT_SAMPLE_RATE = 16000;

const MAX_SPEECH_BASE64_LENGTH = 6 * 1024 * 1024;
const MAX_CAPTION_TEXT_LENGTH = 4000;

export function createConfigMessage(
  sourceLanguage,
  targetLanguage,
  accessToken = "",
  speechEnabled = true,
) {
  return {
    type: "start",
    source_language: sourceLanguage,
    target_language: targetLanguage,
    access_token: accessToken,
    speech_enabled: speechEnabled,
  };
}

export function float32ToPcm16(samples) {
  const buffer = new ArrayBuffer(samples.length * Int16Array.BYTES_PER_ELEMENT);
  const view = new DataView(buffer);

  for (let index = 0; index < samples.length; index += 1) {
    const sample = Math.max(-1, Math.min(1, samples[index]));
    const value = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
    view.setInt16(index * 2, Math.round(value), true);
  }

  return buffer;
}

export function parseServerMessage(rawMessage) {
  try {
    const message = typeof rawMessage === "string" ? JSON.parse(rawMessage) : rawMessage;
    if (!["partial", "final", "clear", "speech_cancelled"].includes(message.type)) {
      return null;
    }

    if (message.type === "clear") {
      return { type: "clear" };
    }
    if (message.type === "speech_cancelled") {
      return isCaptionId(message.caption_id)
        ? { type: "speech_cancelled", captionId: message.caption_id }
        : null;
    }

    const caption = {
      type: message.type,
      source: boundedCaptionText(message.text),
      translated: boundedCaptionText(message.translation),
    };
    if (isCaptionId(message.caption_id)) {
      caption.captionId = message.caption_id;
    }
    return caption;
  } catch {
    return null;
  }
}

function boundedCaptionText(value) {
  if (typeof value !== "string") {
    return "";
  }
  return value
    .replace(/\\r\\n/g, "\n")
    .replace(/\\n/g, "\n")
    .slice(0, MAX_CAPTION_TEXT_LENGTH);
}

export function parseSpeechMessage(rawMessage) {
  try {
    const message = typeof rawMessage === "string" ? JSON.parse(rawMessage) : rawMessage;
    if (
      message.type !== "speech"
      || !isCaptionId(message.caption_id)
      || message.mime_type !== "audio/wav"
      || typeof message.audio_base64 !== "string"
      || message.audio_base64.length === 0
      || message.audio_base64.length > MAX_SPEECH_BASE64_LENGTH
      || !/^[A-Za-z0-9+/]+={0,2}$/.test(message.audio_base64)
      || typeof message.duration_seconds !== "number"
      || !Number.isFinite(message.duration_seconds)
      || message.duration_seconds <= 0
      || message.duration_seconds > 300
    ) {
      return null;
    }
    return {
      audioBase64: message.audio_base64,
      captionId: message.caption_id,
      mimeType: message.mime_type,
      speaker: typeof message.speaker === "string" ? message.speaker : "",
      durationSeconds: message.duration_seconds,
    };
  } catch {
    return null;
  }
}

function isCaptionId(value) {
  return typeof value === "string"
    && value.length <= 64
    && /^caption-[A-Za-z0-9][A-Za-z0-9_-]*$/.test(value);
}
