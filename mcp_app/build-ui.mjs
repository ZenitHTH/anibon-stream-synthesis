import fs from "node:fs";
import path from "node:path";
import esbuild from "esbuild";

const ROOT = import.meta.dirname;
const DIST = path.join(ROOT, "dist");
fs.mkdirSync(DIST, { recursive: true });

const result = await esbuild.build({
  entryPoints: [path.join(ROOT, "ui", "main.mjs")],
  bundle: true,
  minify: true,
  format: "iife",
  write: false,
  platform: "browser",
  target: ["es2022"],
});

const jsBundle = result.outputFiles[0].text;
const html = `<!doctype html>
<html lang="th">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>Anibon Pipeline</title>
<style>
  :root { color-scheme: light dark; }
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 14px;
    background: var(--color-background-primary, #0f1117);
    color: var(--color-text-primary, #e6edf3);
    font-family: var(--font-sans, system-ui, -apple-system, sans-serif);
    font-size: 13px; line-height: 1.45;
  }
  .hdr { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: space-between; margin-bottom: 12px; }
  .title { font-size: 15px; font-weight: 700; letter-spacing: -0.01em; }
  .sub { font-size: 11px; color: var(--color-text-secondary, #8b949e); max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .controls { display: flex; gap: 6px; align-items: center; }
  select, button {
    background: var(--color-background-secondary, #161b22);
    color: var(--color-text-primary, #e6edf3);
    border: 1px solid var(--color-border-primary, #30363d);
    border-radius: 6px; padding: 4px 8px; font-size: 12px; cursor: pointer;
  }
  button.active { border-color: var(--color-ring-info, #58a6ff); color: var(--color-text-info, #58a6ff); }
  .belt { display: grid; grid-template-columns: 1fr auto 1fr auto 1fr; gap: 6px; align-items: stretch; margin-bottom: 12px; }
  @media (max-width: 640px) { .belt { grid-template-columns: 1fr; } .arrow { display: none; } }
  .arrow { display: flex; align-items: center; justify-content: center; color: var(--color-text-secondary, #8b949e); font-weight: 700; }
  .card {
    background: var(--color-background-secondary, #161b22);
    border: 1px solid var(--color-border-primary, #30363d);
    border-radius: 10px; padding: 10px 12px;
  }
  .card-top { display: flex; align-items: center; justify-content: space-between; font-weight: 600; margin-bottom: 6px; }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: #6e7681; display: inline-block; margin-right: 6px; }
  .dot.on { background: var(--color-background-success, #2ea043); box-shadow: 0 0 8px #2ea043; animation: pulse 1.4s infinite; }
  @keyframes pulse { 0%,100% { opacity: 1; } 50% { opacity: 0.45; } }
  .bar { height: 6px; border-radius: 99px; background: var(--color-background-tertiary, #21262d); overflow: hidden; margin: 6px 0; }
  .fill { height: 100%; background: var(--color-background-info, #2f81f7); transition: width .25s ease; }
  .meta { font-size: 11px; color: var(--color-text-secondary, #8b949e); }
  .alert { background: rgba(248, 81, 73, 0.12); border: 1px solid var(--color-border-danger, #f85149); border-radius: 8px; padding: 8px 10px; margin-bottom: 12px; font-size: 12px; }
  .tabs { display: flex; gap: 6px; margin-bottom: 8px; }
  .panel {
    background: var(--color-background-secondary, #161b22);
    border: 1px solid var(--color-border-primary, #30363d);
    border-radius: 10px; padding: 10px; max-height: 290px; overflow: auto;
  }
  .row { padding: 4px 0; border-bottom: 1px solid var(--color-border-secondary, #21262d); font-size: 12px; }
  .row:last-child { border-bottom: 0; }
  pre { margin: 0; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11px; white-space: pre-wrap; word-break: break-word; }
</style>
</head>
<body>
<div id="app">Loading Anibon Pipeline...</div>
<script>${jsBundle}</script>
</body>
</html>
`;

fs.writeFileSync(path.join(DIST, "app.html"), html, "utf8");
console.log(`Built ${path.join(DIST, "app.html")} (${Buffer.byteLength(html)} bytes)`);
