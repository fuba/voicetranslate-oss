import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import vm from "node:vm";

const script = await readFile(new URL("../service-worker.js", import.meta.url), "utf8");
const executableScript = script.replace(
  'import { DEFAULT_WEBSOCKET_URL } from "./shared/deployment-config.js";\n',
  "",
);

function createHarness() {
  let messageListener;
  const tabMessages = [];
  const resolved = Promise.resolve();
  const chrome = {
    runtime: {
      getURL: (path) => `chrome-extension://test/${path}`,
      onInstalled: { addListener() {} },
      onMessage: { addListener: (listener) => { messageListener = listener; } },
      sendMessage: () => resolved,
    },
    storage: {
      local: { get: async () => ({}), set: async () => {} },
      session: {
        get: async () => ({
          session: { active: true, tabId: 7, status: "running", error: null },
        }),
        set: async () => {},
      },
    },
    tabs: {
      onRemoved: { addListener() {} },
      sendMessage(tabId, message) {
        tabMessages.push({ tabId, message: JSON.parse(JSON.stringify(message)) });
        return resolved;
      },
    },
  };
  vm.runInNewContext(executableScript, {
    chrome,
    DEFAULT_WEBSOCKET_URL: "wss://translate.example.test/ws",
  });

  return {
    async ready() {
      await resolved;
    },
    dispatch(message) {
      messageListener(
        message,
        { url: "chrome-extension://test/offscreen/offscreen.html" },
        () => {},
      );
    },
    tabMessages,
  };
}

test("service worker forwards caption pin and release events to the translated tab", async () => {
  const harness = createHarness();
  await harness.ready();

  harness.dispatch({
    type: "OFFSCREEN_CAPTION_PIN",
    captionId: "caption-1",
    state: "active",
  });
  harness.dispatch({ type: "OFFSCREEN_CAPTION_RELEASE", captionId: "caption-1" });

  assert.deepEqual(harness.tabMessages, [
    {
      tabId: 7,
      message: { type: "CAPTION_PIN", captionId: "caption-1", state: "active" },
    },
    { tabId: 7, message: { type: "CAPTION_RELEASE", captionId: "caption-1" } },
  ]);
});
