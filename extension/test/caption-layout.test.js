import test from "node:test";
import assert from "node:assert/strict";

await import("../shared/caption-layout.js");

test("caption density shrinks long translations without truncating them", () => {
  const density = globalThis.VoiceTranslateCaptionDensity;

  assert.equal(density("短い字幕"), "normal");
  assert.equal(density("a".repeat(61)), "dense");
  assert.equal(density("a".repeat(121)), "compact");
  assert.equal(density("a".repeat(221)), "micro");
});
