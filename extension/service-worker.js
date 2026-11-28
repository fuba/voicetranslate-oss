import { DEFAULT_WEBSOCKET_URL } from "./shared/deployment-config.js";

const DEFAULT_SETTINGS = {
  sourceLanguage: "auto",
  targetLanguage: "ja",
  websocketUrl: DEFAULT_WEBSOCKET_URL,
  accessToken: "",
  speechEnabled: true,
};

const OFFSCREEN_URL = chrome.runtime.getURL("offscreen/offscreen.html");
let creatingOffscreenDocument = null;

let session = {
  active: false,
  tabId: null,
  status: "idle",
  error: null,
};
const sessionReady = chrome.storage.session.get("session").then((stored) => {
  if (stored.session) {
    session = stored.session;
  }
});

chrome.runtime.onInstalled.addListener(async () => {
  const stored = await chrome.storage.local.get(DEFAULT_SETTINGS);
  await chrome.storage.local.set({ ...stored, websocketUrl: DEFAULT_WEBSOCKET_URL });
});

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message.type === "START_TRANSLATION") {
    startTranslation(message.tabId, message.settings)
      .then(() => sendResponse({ ok: true, session }))
      .catch((error) => sendResponse({ ok: false, error: error.message }));
    return true;
  }

  if (message.type === "STOP_TRANSLATION") {
    stopTranslation().then(() => sendResponse({ ok: true, session }));
    return true;
  }

  if (message.type === "GET_SESSION") {
    sessionReady.then(() => sendResponse({ ok: true, session }));
    return true;
  }

  if (message.type === "OFFSCREEN_STATUS") {
    handleOffscreenStatus(message);
    return false;
  }

  if (message.type === "OFFSCREEN_CAPTION" && sender.url?.endsWith("offscreen/offscreen.html")) {
    if (session.tabId !== null) {
      chrome.tabs.sendMessage(session.tabId, {
        type: "CAPTION_UPDATE",
        caption: message.caption,
      }).catch(() => undefined);
    }
    return false;
  }

  if (
    ["OFFSCREEN_CAPTION_PIN", "OFFSCREEN_CAPTION_RELEASE"].includes(message.type)
    && sender.url?.endsWith("offscreen/offscreen.html")
  ) {
    if (session.tabId !== null) {
      chrome.tabs.sendMessage(session.tabId, {
        type: message.type === "OFFSCREEN_CAPTION_PIN" ? "CAPTION_PIN" : "CAPTION_RELEASE",
        captionId: message.captionId,
        ...(message.type === "OFFSCREEN_CAPTION_PIN" ? { state: message.state } : {}),
      }).catch(() => undefined);
    }
    return false;
  }

  return false;
});

chrome.tabs.onRemoved.addListener((tabId) => {
  if (tabId === session.tabId) {
    stopTranslation();
  }
});

async function startTranslation(tabId, requestedSettings) {
  await sessionReady;
  if (!Number.isInteger(tabId)) {
    throw new Error("A valid tab is required.");
  }

  const tab = await chrome.tabs.get(tabId);
  if (!tab.url || /^(chrome|edge|about|view-source):/.test(tab.url)) {
    throw new Error("This page cannot be captured by an extension.");
  }

  if (session.active) {
    await stopTranslation();
  }

  const settings = { ...DEFAULT_SETTINGS, ...requestedSettings };
  if (settings.websocketUrl !== DEFAULT_SETTINGS.websocketUrl) {
    throw new Error("Only the configured local translation service is allowed.");
  }
  if (typeof settings.accessToken !== "string" || settings.accessToken.length < 32) {
    throw new Error("An access token is required.");
  }
  await chrome.storage.local.set(settings);
  await ensureContentScript(tabId);
  await ensureOffscreenDocument();

  const streamId = await chrome.tabCapture.getMediaStreamId({ targetTabId: tabId });
  session = { active: true, tabId, status: "connecting", error: null };
  await chrome.storage.session.set({ session });
  await chrome.runtime.sendMessage({
    type: "OFFSCREEN_START",
    streamId,
    settings,
  });
  broadcastSession();
}

async function stopTranslation() {
  await sessionReady;
  const previousTabId = session.tabId;
  session = { active: false, tabId: null, status: "idle", error: null };
  await chrome.storage.session.set({ session });

  if (await hasOffscreenDocument()) {
    await chrome.runtime.sendMessage({ type: "OFFSCREEN_STOP" });
  }
  if (previousTabId !== null) {
    chrome.tabs.sendMessage(previousTabId, { type: "CAPTION_STOP" }).catch(() => undefined);
  }
  broadcastSession();
}

async function ensureOffscreenDocument() {
  if (await hasOffscreenDocument()) {
    return;
  }
  if (!creatingOffscreenDocument) {
    creatingOffscreenDocument = chrome.offscreen.createDocument({
      url: "offscreen/offscreen.html",
      reasons: ["USER_MEDIA", "AUDIO_PLAYBACK"],
      justification: "Capture tab audio and play locally synthesized translations.",
    }).finally(() => {
      creatingOffscreenDocument = null;
    });
  }
  await creatingOffscreenDocument;
}

async function hasOffscreenDocument() {
  const contexts = await chrome.runtime.getContexts({
    contextTypes: ["OFFSCREEN_DOCUMENT"],
    documentUrls: [OFFSCREEN_URL],
  });
  return contexts.length > 0;
}

async function ensureContentScript(tabId) {
  try {
    const response = await chrome.tabs.sendMessage(tabId, { type: "CONTENT_PING" });
    if (response?.ok) {
      return;
    }
  } catch {
    // The script is not present in tabs that predate extension installation.
  }
  await chrome.scripting.executeScript({
    target: { tabId },
    files: [
      "shared/caption-state.js",
      "shared/caption-layout.js",
      "content/content-script.js"
    ],
  });
}

function handleOffscreenStatus(message) {
  if (!session.active) {
    return;
  }
  session.status = message.status;
  session.error = message.error ?? null;
  if (message.status === "error" || message.status === "disconnected") {
    const failedTabId = session.tabId;
    session.active = false;
    session.tabId = null;
    chrome.runtime.sendMessage({ type: "OFFSCREEN_STOP" }).catch(() => undefined);
    if (failedTabId !== null) {
      chrome.tabs.sendMessage(failedTabId, { type: "CAPTION_STOP" }).catch(() => undefined);
    }
  }
  chrome.storage.session.set({ session });
  broadcastSession();
}

function broadcastSession() {
  chrome.runtime.sendMessage({ type: "SESSION_UPDATE", session }).catch(() => undefined);
}
