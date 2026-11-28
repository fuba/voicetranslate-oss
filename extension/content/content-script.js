const HOST_ID = "voicetranslate-caption-host";
let host = null;
let shadow = null;
let captionState = null;

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (message.type === "CONTENT_PING") {
    sendResponse({ ok: true });
    return false;
  } else if (message.type === "CAPTION_UPDATE") {
    renderCaption(message.caption);
  } else if (message.type === "CAPTION_PIN") {
    updateCaptionPin(message.captionId, true, message.state);
  } else if (message.type === "CAPTION_RELEASE") {
    updateCaptionPin(message.captionId, false);
  } else if (message.type === "CAPTION_STOP") {
    removeOverlay();
  }
});

document.addEventListener("fullscreenchange", () => {
  if (host) {
    attachToCurrentRoot();
  }
});

function ensureOverlay() {
  if (host?.isConnected) {
    return;
  }

  host = document.createElement("div");
  host.id = HOST_ID;
  shadow = host.attachShadow({ mode: "closed" });
  shadow.innerHTML = `
    <style>
      :host { all: initial; }
      .captions {
        position: fixed;
        z-index: 2147483647;
        left: 50%;
        bottom: max(4vh, 24px);
        transform: translateX(-50%);
        width: min(720px, calc(100vw - 48px));
        max-height: min(22vh, 180px);
        display: flex;
        flex-direction: column;
        align-items: flex-start;
        justify-content: flex-end;
        gap: 2px;
        overflow: hidden;
        pointer-events: none;
        font-family: Arial, "Noto Sans JP", sans-serif;
        text-align: left;
      }
      .line {
        box-sizing: border-box;
        max-width: 100%;
        width: fit-content;
        padding: 3px 8px;
        border: 0;
        border-radius: 2px;
        color: white;
        background: rgb(0 0 0 / 64%);
        font-size: clamp(15px, 1.45vw, 20px);
        font-weight: 600;
        line-height: 1.3;
        text-shadow: 0 1px 2px rgb(0 0 0 / 95%), 0 0 1px rgb(0 0 0 / 80%);
        overflow-wrap: anywhere;
      }
      .final, .partial {
        display: flex;
        flex-direction: column;
        align-items: flex-start;
        gap: 3px;
        width: 100%;
      }
      .final {
        min-height: 0;
        justify-content: flex-start;
        overflow: hidden;
      }
      .final .line:not(:last-child) { flex: 0 0 auto; }
      .final .line:last-child {
        min-height: 1.3em;
        overflow: hidden;
      }
      .translated {
        display: block;
      }
      .line.dense .translated {
        font-size: clamp(14px, 1.25vw, 17px);
        line-height: 1.26;
      }
      .line.compact .translated {
        font-size: clamp(13px, 1.1vw, 15px);
        line-height: 1.22;
      }
      .line.micro .translated {
        font-size: clamp(11px, .95vw, 13px);
        line-height: 1.18;
      }
      .source {
        margin-top: 2px;
        overflow: hidden;
        color: rgb(255 255 255 / 68%);
        font-size: clamp(11px, 1vw, 14px);
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .final .line {
        opacity: .46;
        background: rgb(0 0 0 / 38%);
      }
      .final .line:nth-last-child(2) { opacity: .64; }
      .final .line:last-child {
        opacity: .9;
        background: rgb(0 0 0 / 58%);
      }
      .final .line.speech-pending {
        opacity: .82;
        background: rgb(0 0 0 / 52%);
      }
      .final .line.speech-active {
        opacity: .96;
        background: rgb(0 0 0 / 66%);
      }
      .final .line:not(:last-child):not(.speech-active) .translated {
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .final .line:not(:last-child):not(.speech-active) .source { display: none; }
      .partial {
        min-height: 0;
        overflow: hidden;
        opacity: .76;
      }
      .partial .line {
        background: rgb(0 0 0 / 46%);
      }
    </style>
    <div class="captions" aria-live="polite">
      <div class="final"></div>
      <div class="partial"></div>
    </div>
  `;
  captionState = new globalThis.VoiceTranslateCaptionState();
  attachToCurrentRoot();
}

function renderCaption(caption) {
  ensureOverlay();
  const finalContainer = shadow.querySelector(".final");
  const partialContainer = shadow.querySelector(".partial");

  captionState.apply(caption);
  const snapshot = captionState.snapshot();
  if (caption.type === "partial") {
    partialContainer.replaceChildren(createCaptionLine(snapshot.partial));
    return;
  }
  finalContainer.replaceChildren(...snapshot.final.map(createCaptionLine));
  partialContainer.replaceChildren(
    ...(snapshot.partial ? [createCaptionLine(snapshot.partial)] : []),
  );
}

function createCaptionLine(caption) {
  const wrapper = document.createElement("div");
  wrapper.className = "line";
  if (caption.speechPending) {
    wrapper.classList.add("speech-pending");
  }
  if (caption.speechActive) {
    wrapper.classList.add("speech-active");
  }
  const translated = document.createElement("div");
  translated.className = "translated";
  const displayedText = caption.translated || caption.source;
  translated.textContent = displayedText;
  wrapper.classList.add(globalThis.VoiceTranslateCaptionDensity(displayedText));
  wrapper.append(translated);

  if (caption.source && caption.translated && caption.source !== caption.translated) {
    const source = document.createElement("div");
    source.className = "source";
    source.textContent = caption.source;
    wrapper.append(source);
  }
  return wrapper;
}

function updateCaptionPin(captionId, pinned, state = "queued") {
  if (!captionState || !shadow || typeof captionId !== "string") {
    return;
  }
  if (pinned) {
    captionState.pin(captionId, state);
  } else {
    captionState.release(captionId);
  }
  const finalContainer = shadow.querySelector(".final");
  const snapshot = captionState.snapshot();
  finalContainer.replaceChildren(...snapshot.final.map(createCaptionLine));
}

function attachToCurrentRoot() {
  const root = document.fullscreenElement || document.documentElement;
  root.append(host);
}

function removeOverlay() {
  host?.remove();
  host = null;
  shadow = null;
  captionState = null;
}
