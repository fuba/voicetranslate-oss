import {
  createConfigMessage,
  DEFAULT_SAMPLE_RATE,
  float32ToPcm16,
  parseSpeechMessage,
  parseServerMessage,
} from "../shared/protocol.js";
import { playbackRateForBacklog } from "../shared/speech-playback.js";

let audioContext = null;
let playbackContext = null;
let playbackGain = null;
let mediaStream = null;
let socket = null;
let captureNode = null;
let socketOverflowed = false;
let terminalServerError = false;
let activeSpeech = null;
let speechQueue = [];
let speechStarting = false;
let speechPlaybackGeneration = 0;
let captureGeneration = 0;

const MAX_SOCKET_BUFFER_BYTES = 1024 * 1024;
const MAX_SPEECH_QUEUE_ITEMS = 4;

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (message.type === "OFFSCREEN_START") {
    startCapture(message.streamId, message.settings)
      .then(sendResponse);
    return true;
  }

  if (message.type === "OFFSCREEN_STOP") {
    stopCapture().then(() => sendResponse({ ok: true }));
    return true;
  }

  return false;
});

async function startCapture(streamId, settings) {
  let generation = null;
  let nextMediaStream = null;
  let nextPlaybackContext = null;
  let nextAudioContext = null;
  let ownershipTransferred = false;

  try {
    await stopCapture();
    generation = ++captureGeneration;
    reportStatus("connecting");

    nextMediaStream = await navigator.mediaDevices.getUserMedia({
      audio: {
        mandatory: {
          chromeMediaSource: "tab",
          chromeMediaSourceId: streamId,
        },
      },
      video: false,
    });
    if (generation !== captureGeneration) {
      return { ok: true };
    }

    nextPlaybackContext = new AudioContext();
    const playbackSource = nextPlaybackContext.createMediaStreamSource(nextMediaStream);
    const nextPlaybackGain = nextPlaybackContext.createGain();
    playbackSource.connect(nextPlaybackGain).connect(nextPlaybackContext.destination);

    nextAudioContext = new AudioContext({ sampleRate: DEFAULT_SAMPLE_RATE });
    await nextAudioContext.audioWorklet.addModule("pcm-worklet.js");
    if (generation !== captureGeneration) {
      return { ok: true };
    }

    const source = nextAudioContext.createMediaStreamSource(nextMediaStream);
    const nextCaptureNode = new AudioWorkletNode(nextAudioContext, "pcm-capture", {
      numberOfInputs: 1,
      numberOfOutputs: 0,
      channelCount: 1,
      channelCountMode: "explicit",
    });
    source.connect(nextCaptureNode);

    const currentSocket = new WebSocket(settings.websocketUrl);
    currentSocket.binaryType = "arraybuffer";
    nextCaptureNode.port.onmessage = ({ data }) => {
      if (
        generation === captureGeneration
        && socket === currentSocket
        && currentSocket.readyState === WebSocket.OPEN
      ) {
        if (currentSocket.bufferedAmount > MAX_SOCKET_BUFFER_BYTES) {
          if (!socketOverflowed) {
            socketOverflowed = true;
            reportStatus("error", "Audio upload cannot keep up; capture was stopped.");
          }
          return;
        }
        currentSocket.send(float32ToPcm16(new Float32Array(data)));
      }
    };

    currentSocket.addEventListener("open", () => {
      if (generation !== captureGeneration || socket !== currentSocket) {
        return;
      }
      currentSocket.send(JSON.stringify(createConfigMessage(
        settings.sourceLanguage,
        settings.targetLanguage,
        settings.accessToken,
        settings.speechEnabled,
      )));
      reportStatus("running");
    });
    currentSocket.addEventListener("message", ({ data }) => {
      if (generation !== captureGeneration || socket !== currentSocket) {
        return;
      }
      if (typeof data !== "string") {
        return;
      }
      let event;
      try {
        event = JSON.parse(data);
      } catch {
        reportStatus("warning", "The server returned an invalid message.");
        return;
      }
      if (event.type === "error") {
        terminalServerError = ["authentication", "capacity", "start", "protocol"].includes(
          event.stage,
        );
        reportStatus(
          terminalServerError ? "error" : "warning",
          `${event.stage}: ${event.message}`,
        );
        return;
      }
      const speech = parseSpeechMessage(event);
      if (speech) {
        enqueueSpeech(speech);
        return;
      }
      const caption = parseServerMessage(event);
      if (caption) {
        if (caption.type === "speech_cancelled") {
          releaseCaption(caption.captionId);
          return;
        }
        reportStatus("running");
        chrome.runtime.sendMessage({ type: "OFFSCREEN_CAPTION", caption });
      }
    });
    currentSocket.addEventListener("error", () => {
      if (generation === captureGeneration && socket === currentSocket) {
        reportStatus("error", "WebSocket connection failed.");
      }
    });
    currentSocket.addEventListener("close", () => {
      if (
        generation === captureGeneration
        && socket === currentSocket
        && mediaStream
        && !terminalServerError
      ) {
        reportStatus("disconnected", "WebSocket connection closed.");
      }
    });

    mediaStream = nextMediaStream;
    playbackContext = nextPlaybackContext;
    playbackGain = nextPlaybackGain;
    audioContext = nextAudioContext;
    captureNode = nextCaptureNode;
    socket = currentSocket;
    ownershipTransferred = true;
    return { ok: true };
  } catch (error) {
    if (generation === null || generation === captureGeneration) {
      const message = error instanceof Error ? error.message : "Capture could not be started.";
      reportStatus("error", message);
      return { ok: false, error: message };
    }
    return { ok: true };
  } finally {
    if (!ownershipTransferred) {
      await disposePendingCapture(
        nextMediaStream,
        nextAudioContext,
        nextPlaybackContext,
      );
    }
  }
}

async function stopCapture() {
  captureGeneration += 1;
  if (captureNode) {
    captureNode.port.onmessage = null;
    captureNode.disconnect();
    captureNode = null;
  }
  const closingSocket = socket;
  socket = null;
  if (closingSocket) {
    closingSocket.close(1000, "Stopped by user");
  }
  if (mediaStream) {
    mediaStream.getTracks().forEach((track) => track.stop());
    mediaStream = null;
  }
  clearSpeechQueue();
  if (audioContext) {
    await audioContext.close();
    audioContext = null;
  }
  if (playbackContext) {
    await playbackContext.close();
    playbackContext = null;
    playbackGain = null;
  }
  socketOverflowed = false;
  terminalServerError = false;
}

function enqueueSpeech(speech) {
  if (speechQueue.length >= MAX_SPEECH_QUEUE_ITEMS) {
    releaseCaption(speechQueue.shift().captionId);
  }
  speechQueue.push(speech);
  updateSpeechRate();
  void playNextSpeech();
}

async function playNextSpeech() {
  if (activeSpeech || speechStarting || speechQueue.length === 0 || !playbackContext) {
    return;
  }
  speechStarting = true;
  const playbackGeneration = ++speechPlaybackGeneration;
  const speech = speechQueue.shift();
  const context = playbackContext;
  let speechAudio = null;
  let failureHandled = false;
  try {
    const binary = atob(speech.audioBase64);
    const bytes = new Uint8Array(binary.length);
    for (let index = 0; index < binary.length; index += 1) {
      bytes[index] = binary.charCodeAt(index);
    }
    if (context !== playbackContext) {
      return;
    }
    speechAudio = new Audio();
    const objectUrl = URL.createObjectURL(new Blob([bytes], { type: speech.mimeType }));
    activeSpeech = { audio: speechAudio, captionId: speech.captionId, objectUrl };
    pinCaption(speech.captionId, "active");
    speechAudio.preload = "auto";
    speechAudio.preservesPitch = true;
    speechAudio.src = objectUrl;
    setOriginalAudioGain(0.22);
    updateSpeechRate();
    speechAudio.addEventListener("ended", () => finishSpeech(speechAudio), { once: true });
    speechAudio.addEventListener("error", () => {
      failureHandled = true;
      failSpeech(speechAudio);
    }, { once: true });
    await speechAudio.play();
  } catch {
    if (context === playbackContext && !failureHandled) {
      if (!speechAudio || !releaseSpeech(speechAudio)) {
        releaseCaption(speech.captionId);
      }
      reportStatus("warning", "VOICEVOX audio could not be decoded or played.");
    }
  } finally {
    if (
      playbackGeneration === speechPlaybackGeneration
      && context === playbackContext
    ) {
      speechStarting = false;
      if (!activeSpeech) {
        void playNextSpeech();
      }
    }
  }
}

function updateSpeechRate() {
  if (!activeSpeech) {
    return;
  }
  const backlogSeconds = speechQueue.reduce(
    (total, speech) => total + speech.durationSeconds,
    0,
  );
  activeSpeech.audio.preservesPitch = true;
  activeSpeech.audio.playbackRate = playbackRateForBacklog(backlogSeconds);
}

function finishSpeech(audio) {
  if (!releaseSpeech(audio)) {
    return;
  }
  void playNextSpeech();
}

function failSpeech(audio) {
  if (!releaseSpeech(audio)) {
    return;
  }
  reportStatus("warning", "VOICEVOX audio could not be decoded or played.");
  void playNextSpeech();
}

function releaseSpeech(audio) {
  if (activeSpeech?.audio !== audio) {
    return false;
  }
  const { captionId, objectUrl } = activeSpeech;
  activeSpeech = null;
  audio.pause();
  audio.removeAttribute?.("src");
  audio.load?.();
  URL.revokeObjectURL(objectUrl);
  releaseCaption(captionId);
  setOriginalAudioGain(1);
  return true;
}

function clearSpeechQueue() {
  for (const speech of speechQueue) {
    releaseCaption(speech.captionId);
  }
  speechQueue = [];
  speechPlaybackGeneration += 1;
  speechStarting = false;
  if (activeSpeech) {
    releaseSpeech(activeSpeech.audio);
  }
  setOriginalAudioGain(1);
}

function pinCaption(captionId, state) {
  chrome.runtime.sendMessage({ type: "OFFSCREEN_CAPTION_PIN", captionId, state });
}

function releaseCaption(captionId) {
  chrome.runtime.sendMessage({ type: "OFFSCREEN_CAPTION_RELEASE", captionId });
}

function setOriginalAudioGain(value) {
  if (!playbackGain || !playbackContext) {
    return;
  }
  playbackGain.gain.setTargetAtTime(value, playbackContext.currentTime, 0.03);
}

async function disposePendingCapture(stream, captureContext, outputContext) {
  stream?.getTracks().forEach((track) => track.stop());
  await Promise.allSettled([
    captureContext?.close(),
    outputContext?.close(),
  ]);
}

function reportStatus(status, error = null) {
  chrome.runtime.sendMessage({ type: "OFFSCREEN_STATUS", status, error });
}
