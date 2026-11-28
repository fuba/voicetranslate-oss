import test from "node:test";
import assert from "node:assert/strict";

await import("../shared/caption-state.js");

const CaptionState = globalThis.VoiceTranslateCaptionState;

test("caption state is available to classic content scripts", () => {
  assert.equal(typeof CaptionState, "function");
});

test("partial captions replace the current hypothesis", () => {
  const captions = new CaptionState({ maxFinal: 2 });

  captions.apply({ type: "partial", source: "hello", translated: "こんにちは" });
  captions.apply({ type: "partial", source: "hello world", translated: "こんにちは世界" });

  assert.deepEqual(captions.snapshot(), {
    partial: { source: "hello world", translated: "こんにちは世界" },
    final: [],
  });
});

test("final captions clear the partial and retain only the configured history", () => {
  const captions = new CaptionState({ maxFinal: 2 });

  captions.apply({ type: "partial", source: "draft", translated: "下書き" });
  captions.apply({ type: "final", source: "one", translated: "一" });
  captions.apply({ type: "final", source: "two", translated: "二" });
  captions.apply({ type: "final", source: "three", translated: "三" });

  assert.deepEqual(captions.snapshot(), {
    partial: null,
    final: [
      { source: "two", translated: "二" },
      { source: "three", translated: "三" },
    ],
  });
});

test("clear removes all captions", () => {
  const captions = new CaptionState();
  captions.apply({ type: "final", source: "done", translated: "完了" });
  captions.apply({ type: "clear" });

  assert.deepEqual(captions.snapshot(), { partial: null, final: [] });
});

test("default history retains the latest three final captions", () => {
  const captions = new CaptionState();

  for (const translated of ["一", "二", "三", "四"]) {
    captions.apply({ type: "final", translated });
  }

  assert.deepEqual(
    captions.snapshot().final.map((caption) => caption.translated),
    ["二", "三", "四"],
  );
});

test("pending speech survives archive pressure and active speech has display priority", () => {
  const captions = new CaptionState({ maxFinal: 3, maxArchive: 3 });

  captions.apply({ type: "final", captionId: "caption-1", translated: "一" });
  for (const captionId of ["caption-2", "caption-3", "caption-4", "caption-5"]) {
    captions.apply({ type: "final", captionId, translated: captionId });
    captions.release(captionId);
  }
  captions.pin("caption-1", "active");

  const activeSnapshot = captions.snapshot().final;
  assert.equal(activeSnapshot.length, 3);
  assert.deepEqual(
    activeSnapshot.map((caption) => caption.captionId),
    ["caption-1", "caption-4", "caption-5"],
  );
  assert.equal(activeSnapshot[0].speechActive, true);

  captions.release("caption-1");
  assert.deepEqual(
    captions.snapshot().final.map((caption) => caption.captionId),
    ["caption-3", "caption-4", "caption-5"],
  );
});

test("duplicate final caption IDs replace archived content without adding a row", () => {
  const captions = new CaptionState();

  captions.apply({ type: "final", captionId: "caption-1", translated: "古い翻訳" });
  captions.apply({ type: "final", captionId: "caption-1", translated: "新しい翻訳" });

  assert.deepEqual(captions.snapshot().final, [{
    captionId: "caption-1",
    source: "",
    translated: "新しい翻訳",
    speechPending: true,
  }]);
});

test("captions evicted from the bounded archive cannot be restored by a late pin", () => {
  const captions = new CaptionState({ maxFinal: 2, maxArchive: 3 });

  for (const captionId of ["caption-1", "caption-2", "caption-3", "caption-4"]) {
    captions.apply({ type: "final", captionId, translated: captionId });
    captions.release(captionId);
  }
  captions.pin("caption-1");
  captions.pin("caption-2");

  assert.deepEqual(
    captions.snapshot().final.map((caption) => caption.captionId),
    ["caption-3", "caption-4"],
  );
});
