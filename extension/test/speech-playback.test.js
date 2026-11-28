import test from "node:test";
import assert from "node:assert/strict";

import { playbackRateForBacklog } from "../shared/speech-playback.js";

test("playback only accelerates after translated speech starts backing up", () => {
  assert.equal(playbackRateForBacklog(0), 1);
  assert.equal(playbackRateForBacklog(1.49), 1);
  assert.equal(playbackRateForBacklog(1.5), 1.1);
  assert.equal(playbackRateForBacklog(3.99), 1.1);
  assert.equal(playbackRateForBacklog(4), 1.2);
  assert.equal(playbackRateForBacklog(7.99), 1.2);
  assert.equal(playbackRateForBacklog(8), 1.3);
  assert.equal(playbackRateForBacklog(60), 1.3);
});
