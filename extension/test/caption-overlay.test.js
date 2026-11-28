import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import vm from "node:vm";

const extensionRoot = new URL("../", import.meta.url);
const classicScripts = await Promise.all([
  "shared/caption-state.js",
  "shared/caption-layout.js",
  "content/content-script.js",
].map((path) => readFile(new URL(path, extensionRoot), "utf8")));
const manifest = JSON.parse(await readFile(new URL("manifest.json", extensionRoot), "utf8"));
const serviceWorker = await readFile(new URL("service-worker.js", extensionRoot), "utf8");

class FakeElement {
  constructor() {
    this.children = [];
    this.className = "";
    this.classList = { add: (name) => { this.className += ` ${name}`; } };
    this.isConnected = false;
    this.textContent = "";
  }

  append(...children) {
    for (const child of children) {
      child.parent = this;
      child.isConnected = true;
      this.children.push(child);
    }
  }

  remove() {
    if (this.parent) {
      this.parent.children = this.parent.children.filter((child) => child !== this);
    }
    this.isConnected = false;
  }

  replaceChildren(...children) {
    this.children = [];
    this.append(...children);
  }

  get childElementCount() {
    return this.children.length;
  }

  get firstElementChild() {
    return this.children[0] ?? null;
  }
}

class FakeShadowRoot {
  constructor() {
    this.containers = new Map();
    this.markup = "";
  }

  set innerHTML(markup) {
    this.markup = markup;
    this.containers.set(".final", new FakeElement());
    this.containers.set(".partial", new FakeElement());
  }

  querySelector(selector) {
    return this.containers.get(selector) ?? null;
  }
}

function createHarness() {
  let listener;
  let shadow;
  const documentElement = new FakeElement();
  const document = {
    fullscreenElement: null,
    documentElement,
    addEventListener() {},
    createElement() {
      const element = new FakeElement();
      element.attachShadow = () => {
        shadow = new FakeShadowRoot();
        return shadow;
      };
      return element;
    },
  };
  const context = {
    chrome: {
      runtime: {
        onMessage: { addListener: (callback) => { listener = callback; } },
      },
    },
    document,
  };
  context.globalThis = context;
  vm.createContext(context);
  for (const classicScript of classicScripts) {
    vm.runInContext(classicScript, context);
  }

  return {
    dispatch(message) {
      listener(message, {}, () => {});
    },
    send(caption) {
      listener({ type: "CAPTION_UPDATE", caption }, {}, () => {});
    },
    get finalLines() {
      return shadow.querySelector(".final").children;
    },
    get partialLines() {
      return shadow.querySelector(".partial").children;
    },
    get css() {
      return shadow.markup.match(/<style>([\s\S]*?)<\/style>/)?.[1] ?? "";
    },
  };
}

test("content script loads caption history before rendering code", () => {
  assert.deepEqual(manifest.content_scripts[0].js.slice(-3), [
    "shared/caption-state.js",
    "shared/caption-layout.js",
    "content/content-script.js",
  ]);
  assert.match(serviceWorker, /files:\s*\[\s*"shared\/caption-state\.js",\s*"shared\/caption-layout\.js",\s*"content\/content-script\.js"\s*\]/);
});

test("overlay retains the latest three final captions while speech catches up", () => {
  const overlay = createHarness();

  for (const translated of ["一", "二", "三", "四"]) {
    overlay.send({ type: "final", translated });
  }

  assert.deepEqual(
    overlay.finalLines.map((line) => line.children[0].textContent),
    ["二", "三", "四"],
  );
});

test("overlay prioritizes active speech without exceeding three visible captions", () => {
  const overlay = createHarness();

  for (const captionId of ["caption-1", "caption-2", "caption-3", "caption-4"]) {
    overlay.send({ type: "final", captionId, translated: captionId });
  }
  overlay.dispatch({ type: "CAPTION_PIN", captionId: "caption-1", state: "active" });
  assert.deepEqual(
    overlay.finalLines.map((line) => line.children[0].textContent),
    ["caption-1", "caption-3", "caption-4"],
  );

  overlay.dispatch({ type: "CAPTION_RELEASE", captionId: "caption-1" });
  assert.deepEqual(
    overlay.finalLines.map((line) => line.children[0].textContent),
    ["caption-2", "caption-3", "caption-4"],
  );
});

test("overlay uses restrained YouTube-like caption styling", () => {
  const overlay = createHarness();
  overlay.send({ type: "partial", translated: "字幕" });

  assert.match(overlay.css, /\.captions\s*\{[^}]*bottom:\s*max\(/s);
  assert.match(overlay.css, /\.captions\s*\{[^}]*max-height:\s*min\(/s);
  assert.match(overlay.css, /\.captions\s*\{[^}]*text-align:\s*left/s);
  assert.match(overlay.css, /\.final,\s*\.partial\s*\{[^}]*align-items:\s*flex-start/s);
  assert.match(overlay.css, /\.line\s*\{[^}]*width:\s*fit-content/s);
  assert.match(overlay.css, /\.final\s*\{[^}]*justify-content:\s*flex-start/s);
  assert.match(overlay.css, /\.line\s*\{[^}]*background:\s*rgb\(0\s+0\s+0\s*\/\s*(?:[1-8]?\d(?:\.\d+)?%|0?\.\d+)\s*\)/s);
  assert.match(overlay.css, /\.line\s*\{[^}]*text-shadow:/s);
  assert.doesNotMatch(overlay.css, /backdrop-filter:/);
  assert.doesNotMatch(overlay.css, /border-left:/);
});
