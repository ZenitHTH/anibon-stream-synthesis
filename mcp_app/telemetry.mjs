import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const ERR_RE = /\b(WARN|ERROR|FAILED|Traceback)\b|dropped out-of-range/i;

function readJsonSafe(filePath, fallback = null) {
  try {
    if (!fs.existsSync(filePath)) return fallback;
    return JSON.parse(fs.readFileSync(filePath, "utf8"));
  } catch {
    return fallback;
  }
}

function readLinesSafe(filePath) {
  try {
    return fs.existsSync(filePath) ? fs.readFileSync(filePath, "utf8").split(/\r?\n/) : [];
  } catch {
    return [];
  }
}

function countMatchingFiles(dirPath, prefix, ext) {
  try {
    if (!fs.existsSync(dirPath)) return 0;
    return fs.readdirSync(dirPath).filter((f) => f.startsWith(prefix) && f.endsWith(ext)).length;
  } catch {
    return 0;
  }
}

export function listWorkspaces(homeDir = os.homedir()) {
  try {
    return fs
      .readdirSync(homeDir, { withFileTypes: true })
      .filter((d) => d.isDirectory() && d.name.startsWith("youtube_") && d.name.endsWith("_workspace"))
      .map((d) => {
        const full = path.join(homeDir, d.name);
        return { path: full, name: d.name, mtime: fs.statSync(full).mtimeMs };
      })
      .sort((a, b) => b.mtime - a.mtime)
      .map(({ path: p, name }) => ({ path: p, name }));
  } catch {
    return [];
  }
}

function pickActiveLog(ws) {
  const candidates = ["stream_pipeline.log", "prechunk_stem.log", "timestamper.log"]
    .map((n) => path.join(ws, n))
    .filter((p) => fs.existsSync(p));
  candidates.sort((a, b) => fs.statSync(b).mtimeMs - fs.statSync(a).mtimeMs);
  return candidates[0] || "";
}

function parseRxStats(ws, logLines, namedAnchorsCount) {
  const cacheDir = path.join(ws, "whisper_slices_cache");
  const done = countMatchingFiles(cacheDir, "slice_", ".json");
  let total = done;
  let active = false;
  for (let i = logLines.length - 1; i >= 0; i -= 1) {
    const line = logLines[i];
    const m1 = line.match(/slice\s+(\d+)\/(\d+)/i) || line.match(/(\d+)\s+slices of/i);
    if (m1) {
      total = Number(m1[2] || m1[1]) || total;
      active = done < total;
      break;
    }
  }
  const pct = total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0;
  const failed = logLines.filter((l) => /\[FAILED\]|rx7600.*FAILED/i.test(l)).length;
  return { done, total, pct, failed, shazamCount: namedAnchorsCount, active: active && done < total };
}

function parseQcStats(ws, logLines) {
  const totalChunks = countMatchingFiles(path.join(ws, "chunks"), "chunk_", ".txt") ||
    countMatchingFiles(path.join(ws, "chunks"), "chunk_", ".json");
  const enriched = countMatchingFiles(path.join(ws, "enrichment"), "chunk_", ".json");
  const mood = readJsonSafe(path.join(ws, "mood_555.json"), {});
  const vals = mood && typeof mood === "object" ? Object.values(mood) : [];
  const memePulseCount = vals.filter((v) => v && v.verdict === "MEME_PULSE").length;
  const hallMatch = [...logLines].reverse().find((l) => /\[Task \d+\/(\d+)\]/.test(l));
  const hallucinationTasks = hallMatch ? Number(hallMatch.match(/\[Task \d+\/(\d+)\]/)[1]) : 0;
  return { enriched, totalChunks, moodCount: vals.length, memePulseCount, hallucinationTasks };
}

function parseP100Stats(ws, totalChunks, logLines) {
  const outDir = path.join(ws, "recursive_outputs");
  const done = countMatchingFiles(outDir, "chunk_", ".json");
  let activeChunk = "";
  let model = "";
  for (let i = logLines.length - 1; i >= 0; i -= 1) {
    if (!activeChunk) {
      const mc = logLines[i].match(/(chunk_\d+)\s*\|.*->\s*running/);
      if (mc) activeChunk = mc[1];
    }
    if (!model) {
      const mm = logLines[i].match(/auto-selected:\s*(\S+)/);
      if (mm) model = mm[1];
    }
    if (activeChunk && model) break;
  }
  const total = Math.max(totalChunks, done);
  const pct = total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0;
  return { done, total, pct, activeChunk, model };
}

function chunkIndex(fileName) {
  const m = fileName.match(/(\d+)/);
  return m ? Number(m[1]) : 0;
}

function collectRecentTimestamps(ws) {
  const state = readJsonSafe(path.join(ws, "anibon_timestamper_state.json"), null);
  const allTxt = path.join(ws, "all_timestamps.txt");
  const txtLines = fs.existsSync(allTxt)
    ? readLinesSafe(allTxt).map((l) => l.trim()).filter(Boolean)
    : [];

  // Only trust all_timestamps.txt when run is complete; otherwise a prior smoke test shadows live progress.
  if (state?.phase === "complete" && txtLines.length) return txtLines;
  if (Array.isArray(state?.all_timestamps) && state.all_timestamps.length) {
    return state.all_timestamps.map((l) => String(l).trim()).filter(Boolean);
  }

  const outDir = path.join(ws, "recursive_outputs");
  if (fs.existsSync(outDir)) {
    const files = fs
      .readdirSync(outDir)
      .filter((f) => f.startsWith("chunk_") && f.endsWith(".json"))
      .sort((a, b) => chunkIndex(a) - chunkIndex(b));
    const stamps = [];
    for (const f of files) {
      const d = readJsonSafe(path.join(outDir, f), {});
      for (const st of d?.timestamps || []) stamps.push(st);
    }
    if (stamps.length) return stamps;
  }
  return txtLines;
}

export function readPipelineStatus(workspacePath = "") {
  const workspaces = listWorkspaces();
  const chosen = workspacePath && fs.existsSync(workspacePath) ? workspacePath : workspaces[0]?.path || "";
  if (!chosen) {
    return { workspace: "", videoTitle: "No workspace found", workspaces, rx7600: { done: 0, total: 0, pct: 0, failed: 0, shazamCount: 0, active: false }, qcPrep: { enriched: 0, totalChunks: 0, moodCount: 0, memePulseCount: 0, hallucinationTasks: 0 }, p100: { done: 0, total: 0, pct: 0, stampsCount: 0, activeChunk: "", model: "" }, songs: [], recentTimestamps: [], errors: [], logTail: [] };
  }
  const info = readJsonSafe(path.join(chosen, "info.json"), {});
  const logPath = pickActiveLog(chosen);
  const logLines = logPath ? readLinesSafe(logPath).filter(Boolean) : [];
  const anchors = readJsonSafe(path.join(chosen, "music_anchors.json"), []);
  const namedAnchors = (Array.isArray(anchors) ? anchors : []).filter((a) => a && (a.title || a.artist));
  const rx7600 = parseRxStats(chosen, logLines, namedAnchors.length);
  const qcPrep = parseQcStats(chosen, logLines);
  const p100Base = parseP100Stats(chosen, qcPrep.totalChunks, logLines);
  const recentTimestamps = collectRecentTimestamps(chosen);
  const p100 = { ...p100Base, stampsCount: recentTimestamps.length };
  const songs = namedAnchors.slice(0, 12).map((a) => ({
    title: a.title || "", artist: a.artist || "", genre: a.genre || "", about: a.about || "", offsetMs: a.offset_ms || 0,
  }));
  const errors = logLines.filter((l) => ERR_RE.test(l)).slice(-10);
  return {
    workspace: chosen,
    videoTitle: info?.title || path.basename(chosen),
    activeLog: logPath ? path.basename(logPath) : "",
    workspaces,
    rx7600,
    qcPrep,
    p100,
    songs,
    recentTimestamps,
    errors,
    logTail: logLines.slice(-20),
  };
}
