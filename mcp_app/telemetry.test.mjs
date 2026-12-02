import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { readPipelineStatus } from "./telemetry.mjs";

function makeTempWs() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "anibon-telemetry-"));
}

test("ignores stale all_timestamps.txt during active recursive_loop and filters unnamed music anchors", () => {
  const ws = makeTempWs();
  try {
    fs.writeFileSync(path.join(ws, "all_timestamps.txt"), "00:01:14 - [Talk] stale\n");
    fs.writeFileSync(
      path.join(ws, "anibon_timestamper_state.json"),
      JSON.stringify({
        phase: "recursive_loop",
        all_timestamps: ["00:01:14 - [Talk] one", "00:08:45 - [Talk] two", "00:11:26 - [Talk] three"],
      }),
    );
    fs.writeFileSync(
      path.join(ws, "music_anchors.json"),
      JSON.stringify([
        { symbol: "[เพลง]", offset_ms: 1000 },
        { title: "Real Song", artist: "Artist", offset_ms: 2000 },
      ]),
    );
    const status = readPipelineStatus(ws);
    assert.equal(status.p100.stampsCount, 3);
    assert.equal(status.recentTimestamps.length, 3);
    assert.equal(status.rx7600.shazamCount, 1);
    assert.deepEqual(status.songs.map((s) => s.title), ["Real Song"]);
  } finally {
    fs.rmSync(ws, { recursive: true, force: true });
  }
});

test("uses all_timestamps.txt when phase is complete and sorts recursive_outputs numerically", () => {
  const ws = makeTempWs();
  try {
    const outDir = path.join(ws, "recursive_outputs");
    fs.mkdirSync(outDir);
    fs.writeFileSync(path.join(outDir, "chunk_02.json"), JSON.stringify({ timestamps: ["00:02:00 - [Talk] two"] }));
    fs.writeFileSync(path.join(outDir, "chunk_10.json"), JSON.stringify({ timestamps: ["00:10:00 - [Talk] ten"] }));
    fs.writeFileSync(path.join(outDir, "chunk_100.json"), JSON.stringify({ timestamps: ["01:40:00 - [Talk] hundred"] }));
    const live = readPipelineStatus(ws);
    assert.deepEqual(live.recentTimestamps, [
      "00:02:00 - [Talk] two",
      "00:10:00 - [Talk] ten",
      "01:40:00 - [Talk] hundred",
    ]);

    fs.writeFileSync(path.join(ws, "all_timestamps.txt"), "00:02:00 - [Talk] final\n");
    fs.writeFileSync(path.join(ws, "anibon_timestamper_state.json"), JSON.stringify({ phase: "complete" }));
    const done = readPipelineStatus(ws);
    assert.deepEqual(done.recentTimestamps, ["00:02:00 - [Talk] final"]);
  } finally {
    fs.rmSync(ws, { recursive: true, force: true });
  }
});
