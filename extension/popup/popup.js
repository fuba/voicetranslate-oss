import { DEFAULT_WEBSOCKET_URL } from "../shared/deployment-config.js";

const DEFAULT_SETTINGS = {
  sourceLanguage: "auto",
  targetLanguage: "ja",
  websocketUrl: DEFAULT_WEBSOCKET_URL,
  accessToken: "",
  speechEnabled: true,
};

const sourceLanguage = document.querySelector("#sourceLanguage");
const targetLanguage = document.querySelector("#targetLanguage");
const websocketUrl = document.querySelector("#websocketUrl");
const accessToken = document.querySelector("#accessToken");
const speechEnabled = document.querySelector("#speechEnabled");
const toggle = document.querySelector("#toggle");
const status = document.querySelector("#status");
let session = { active: false, status: "idle", error: null };

initialize();

toggle.addEventListener("click", async () => {
  toggle.disabled = true;
  status.classList.remove("error");

  try {
    if (session.active) {
      const response = await chrome.runtime.sendMessage({ type: "STOP_TRANSLATION" });
      session = response.session;
    } else {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      const settings = readSettings();
      await chrome.storage.local.set(settings);
      const response = await chrome.runtime.sendMessage({
        type: "START_TRANSLATION",
        tabId: tab?.id,
        settings,
      });
      if (!response.ok) {
        throw new Error(response.error);
      }
      session = response.session;
    }
    renderSession();
  } catch (error) {
    status.textContent = error.message;
    status.classList.add("error");
  } finally {
    toggle.disabled = false;
  }
});

chrome.runtime.onMessage.addListener((message) => {
  if (message.type === "SESSION_UPDATE") {
    session = message.session;
    renderSession();
  }
});

async function initialize() {
  const settings = await chrome.storage.local.get(DEFAULT_SETTINGS);
  sourceLanguage.value = settings.sourceLanguage;
  targetLanguage.value = settings.targetLanguage;
  websocketUrl.value = settings.websocketUrl;
  accessToken.value = settings.accessToken;
  speechEnabled.checked = settings.speechEnabled;

  const response = await chrome.runtime.sendMessage({ type: "GET_SESSION" });
  session = response.session;
  renderSession();
}

function readSettings() {
  const url = websocketUrl.value.trim();
  const source = sourceLanguage.value.trim();
  const target = targetLanguage.value.trim();
  const languagePattern = /^[a-z]{2,3}(?:-[A-Za-z]{2,8})?$/;
  if (url !== DEFAULT_SETTINGS.websocketUrl) {
    throw new Error("接続先は配布時に設定された翻訳サービスのみ利用できます。");
  }
  if (source !== "auto" && !languagePattern.test(source)) {
    throw new Error("音声言語は auto または en、ja のような言語コードで指定してください。");
  }
  if (!languagePattern.test(target)) {
    throw new Error("翻訳先は en、ja のような言語コードで指定してください。");
  }
  if (accessToken.value.length < 32) {
    throw new Error("アクセストークンを入力してください。");
  }
  return {
    sourceLanguage: source,
    targetLanguage: target,
    websocketUrl: url,
    accessToken: accessToken.value,
    speechEnabled: speechEnabled.checked,
  };
}

function renderSession() {
  toggle.dataset.active = String(session.active);
  toggle.textContent = session.active ? "字幕を停止" : "字幕を開始";
  status.classList.toggle("error", session.status === "error");

  const labels = {
    idle: "停止中",
    connecting: "接続中…",
    running: "字幕を生成中",
    disconnected: "接続が切断されました",
    warning: session.error || "一部の処理でエラーが発生しました",
    error: session.error || "エラーが発生しました",
  };
  status.textContent = labels[session.status] || session.status;
}
