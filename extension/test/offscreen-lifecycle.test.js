import test from "node:test";
import assert from "node:assert/strict";

test("capture resources are released when Web Audio setup fails", async () => {
  let messageListener;
  let stopped = false;
  const statuses = [];
  const stream = {
    getTracks() {
      return [{ stop() { stopped = true; } }];
    },
  };

  globalThis.chrome = {
    runtime: {
      onMessage: {
        addListener(listener) {
          messageListener = listener;
        },
      },
      sendMessage(message) {
        statuses.push(message);
      },
    },
  };
  Object.defineProperty(globalThis, "navigator", {
    configurable: true,
    value: {
      mediaDevices: {
        async getUserMedia() {
          return stream;
        },
      },
    },
  });
  globalThis.AudioContext = class {
    createMediaStreamSource() {
      throw new Error("audio setup failed");
    }

    async close() {}
  };

  await import("../offscreen/offscreen.js");
  const response = await new Promise((resolve) => {
    messageListener(
      {
        type: "OFFSCREEN_START",
        streamId: "test-stream",
        settings: {},
      },
      {},
      resolve,
    );
  });

  assert.deepEqual(response, { ok: false, error: "audio setup failed" });
  assert.equal(stopped, true);
  assert.equal(
    statuses.some(
      (message) => message.type === "OFFSCREEN_STATUS" && message.status === "error",
    ),
    true,
  );
});

let moduleImportSequence = 0;

async function createSpeechPlaybackHarness({
  deferCaptureClose = false,
  failObjectUrlCreation = false,
} = {}) {
  let messageListener;
  let socket;
  let contextCount = 0;
  let resolveCaptureClose = () => {};
  const audioElements = [];
  const revokedUrls = [];
  const runtimeMessages = [];
  const captureClosePromise = deferCaptureClose
    ? new Promise((resolve) => { resolveCaptureClose = resolve; })
    : Promise.resolve();

  globalThis.chrome = {
    runtime: {
      onMessage: {
        addListener(listener) {
          messageListener = listener;
        },
      },
      sendMessage(message) {
        runtimeMessages.push(message);
      },
    },
  };
  Object.defineProperty(globalThis, "navigator", {
    configurable: true,
    value: {
      mediaDevices: {
        async getUserMedia() {
          return { getTracks: () => [{ stop() {} }] };
        },
      },
    },
  });

  class FakeAudioElement {
    constructor() {
      this.preservesPitch = false;
      this.playbackRate = 1;
      this.listeners = new Map();
      this.playCalls = 0;
      this.pauseCalls = 0;
      audioElements.push(this);
    }

    addEventListener(type, listener) {
      this.listeners.set(type, listener);
    }

    async play() {
      this.playCalls += 1;
    }

    pause() {
      this.pauseCalls += 1;
    }
  }

  globalThis.Audio = FakeAudioElement;
  globalThis.URL.createObjectURL = () => {
    if (failObjectUrlCreation) {
      throw new Error("object URL creation failed");
    }
    return "blob:translated-speech";
  };
  globalThis.URL.revokeObjectURL = (url) => revokedUrls.push(url);
  globalThis.AudioContext = class {
    constructor() {
      contextCount += 1;
      this.isCaptureContext = contextCount === 2;
      this.currentTime = 0;
      this.destination = {};
      this.audioWorklet = { addModule: async () => {} };
    }

    createMediaStreamSource() {
      return { connect: (node) => node };
    }

    createGain() {
      return {
        connect() { return this; },
        gain: { setTargetAtTime() {} },
      };
    }

    async close() {
      if (this.isCaptureContext) {
        await captureClosePromise;
      }
    }
  };
  globalThis.AudioWorkletNode = class {
    constructor() {
      this.port = {};
    }

    disconnect() {}
  };
  globalThis.WebSocket = class {
    static OPEN = 1;

    constructor() {
      this.listeners = new Map();
      socket = this;
    }

    addEventListener(type, listener) {
      this.listeners.set(type, listener);
    }

    close() {}
  };

  await import(`../offscreen/offscreen.js?pitch-preservation=${++moduleImportSequence}`);
  const startResponse = await new Promise((resolve) => {
    messageListener(
      {
        type: "OFFSCREEN_START",
        streamId: "test-stream",
        settings: {},
      },
      {},
      resolve,
    );
  });
  assert.deepEqual(startResponse, { ok: true });

  const emitSpeech = (captionId, durationSeconds) => socket.listeners.get("message")({
    data: JSON.stringify({
      type: "speech",
      caption_id: captionId,
      mime_type: "audio/wav",
      audio_base64: "UklGRg==",
      duration_seconds: durationSeconds,
    }),
  });
  const emitCancellation = (captionId) => socket.listeners.get("message")({
    data: JSON.stringify({ type: "speech_cancelled", caption_id: captionId }),
  });

  return {
    audioElements,
    emitCancellation,
    emitSpeech,
    resolveCaptureClose,
    revokedUrls,
    runtimeMessages,
    stop: () => new Promise((resolve) => {
      messageListener({ type: "OFFSCREEN_STOP" }, {}, resolve);
    }),
  };
}

test("backlog playback preserves pitch while accelerating translated speech", async () => {
  const { audioElements, emitSpeech, revokedUrls } = await createSpeechPlaybackHarness();
  emitSpeech("caption-1", 1);
  emitSpeech("caption-2", 8);
  await new Promise((resolve) => setImmediate(resolve));

  assert.equal(audioElements.length, 1);
  assert.equal(audioElements[0].preservesPitch, true);
  assert.equal(audioElements[0].playbackRate, 1.3);
  assert.equal(audioElements[0].playCalls, 1);

  const ended = audioElements[0].listeners.get("ended") ?? audioElements[0].onended;
  ended();
  assert.deepEqual(revokedUrls, ["blob:translated-speech"]);
});

test("stop releases active speech before waiting for audio contexts to close", async () => {
  const {
    audioElements,
    emitSpeech,
    resolveCaptureClose,
    revokedUrls,
    runtimeMessages,
    stop,
  } = await createSpeechPlaybackHarness({ deferCaptureClose: true });
  emitSpeech("caption-1", 1);
  emitSpeech("caption-2", 8);
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(audioElements.length, 1);

  const stopResponse = stop();
  await Promise.resolve();
  try {
    assert.deepEqual(
      {
        audioElementCount: audioElements.length,
        pauseCalls: audioElements[0].pauseCalls,
        revokedUrls: [...revokedUrls],
      },
      {
        audioElementCount: 1,
        pauseCalls: 1,
        revokedUrls: ["blob:translated-speech"],
      },
    );
    assert.deepEqual(
      runtimeMessages
        .filter((message) => message.type === "OFFSCREEN_CAPTION_RELEASE")
        .map((message) => message.captionId)
        .sort(),
      ["caption-1", "caption-2"],
    );
  } finally {
    resolveCaptureClose();
    await stopResponse;
  }
});

test("speech captions become active on playback and are released after playback", async () => {
  const { audioElements, emitSpeech, runtimeMessages } = await createSpeechPlaybackHarness();
  emitSpeech("caption-1", 1);
  await new Promise((resolve) => setImmediate(resolve));

  assert.equal(
    runtimeMessages.some(
      (message) => message.type === "OFFSCREEN_CAPTION_PIN"
        && message.captionId === "caption-1"
        && message.state === "active",
    ),
    true,
  );

  audioElements[0].listeners.get("ended")();
  assert.equal(
    runtimeMessages.some(
      (message) => message.type === "OFFSCREEN_CAPTION_RELEASE"
        && message.captionId === "caption-1",
    ),
    true,
  );
});

test("server speech cancellation releases a pending caption before audio arrives", async () => {
  const { emitCancellation, runtimeMessages } = await createSpeechPlaybackHarness();

  emitCancellation("caption-1");

  assert.equal(
    runtimeMessages.some(
      (message) => message.type === "OFFSCREEN_CAPTION_RELEASE"
        && message.captionId === "caption-1",
    ),
    true,
  );
});

test("queued speech is not marked active until its playback starts", async () => {
  const { audioElements, emitSpeech, runtimeMessages } = await createSpeechPlaybackHarness();
  emitSpeech("caption-1", 1);
  emitSpeech("caption-2", 1);
  await new Promise((resolve) => setImmediate(resolve));

  assert.deepEqual(
    runtimeMessages
      .filter((message) => message.type === "OFFSCREEN_CAPTION_PIN")
      .map((message) => [message.captionId, message.state]),
    [["caption-1", "active"]],
  );

  audioElements[0].listeners.get("ended")();
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(
    runtimeMessages
      .filter((message) => message.type === "OFFSCREEN_CAPTION_PIN")
      .map((message) => [message.captionId, message.state]),
    [["caption-1", "active"], ["caption-2", "active"]],
  );
});

test("speech queue overflow releases the dropped caption", async () => {
  const { emitSpeech, runtimeMessages } = await createSpeechPlaybackHarness();
  emitSpeech("caption-1", 1);
  await new Promise((resolve) => setImmediate(resolve));
  for (const captionId of ["caption-2", "caption-3", "caption-4", "caption-5", "caption-6"]) {
    emitSpeech(captionId, 1);
  }

  assert.equal(
    runtimeMessages.some(
      (message) => message.type === "OFFSCREEN_CAPTION_RELEASE"
        && message.captionId === "caption-2",
    ),
    true,
  );
});

test("speech caption is released when audio setup fails before playback", async () => {
  const { emitSpeech, runtimeMessages } = await createSpeechPlaybackHarness({
    failObjectUrlCreation: true,
  });
  emitSpeech("caption-1", 1);
  await new Promise((resolve) => setImmediate(resolve));

  assert.equal(
    runtimeMessages.some(
      (message) => message.type === "OFFSCREEN_CAPTION_RELEASE"
        && message.captionId === "caption-1",
    ),
    true,
  );
});
