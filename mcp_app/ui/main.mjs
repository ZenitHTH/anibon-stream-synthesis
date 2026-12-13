import { App, applyDocumentTheme, applyHostStyleVariables } from "@modelcontextprotocol/ext-apps";

const app = new App({ name: "Anibon Pipeline", version: "1.0.0" }, {});
const state = { data: null, tab: "stamps", auto: true, workspace: "", timer: null, loading: false };

function el(tag, attrs = {}, children = []) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) node.setAttribute(k, String(v));
  }
  for (const c of children) {
    if (c !== null && c !== undefined) node.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
  }
  return node;
}

function fmtOffset(ms) {
  const s = Math.max(0, Math.floor((ms || 0) / 1000));
  const h = String(Math.floor(s / 3600)).padStart(2, "0");
  const m = String(Math.floor((s % 3600) / 60)).padStart(2, "0");
  const sec = String(s % 60).padStart(2, "0");
  return `${h}:${m}:${sec}`;
}

function stationCard(name, active, pct, line1, line2) {
  return el("div", { class: "card" }, [
    el("div", { class: "card-top" }, [
      el("span", {}, [el("span", { class: `dot${active ? " on" : ""}` }), name]),
      el("span", { text: `${pct}%` }),
    ]),
    el("div", { class: "bar" }, [el("div", { class: "fill", style: `width:${pct}%` })]),
    el("div", { class: "meta", text: line1 }),
    el("div", { class: "meta", text: line2 }),
  ]);
}

function renderHeader(d) {
  const sel = el("select", {
    onchange: (e) => {
      state.workspace = e.target.value;
      refreshNow();
    },
  });
  for (const w of d.workspaces || []) {
    const opt = el("option", { value: w.path, text: w.name });
    if (w.path === d.workspace) opt.selected = true;
    sel.appendChild(opt);
  }
  const autoBtn = el("button", {
    class: state.auto ? "active" : "",
    text: state.auto ? "Live 3s: ON" : "Live 3s: OFF",
    onclick: () => {
      state.auto = !state.auto;
      schedulePoll();
      render();
    },
  });
  const refBtn = el("button", { text: state.loading ? "..." : "Refresh", onclick: refreshNow });
  return el("div", { class: "hdr" }, [
    el("div", { style: "min-width:0;flex:1" }, [
      el("div", { class: "title", text: "Anibon Stream Conveyor" }),
      el("div", { class: "sub", text: `${d.videoTitle || ""}${d.activeLog ? ` • ${d.activeLog}` : ""}` }),
    ]),
    el("div", { class: "controls" }, [sel, autoBtn, refBtn]),
  ]);
}

function renderBelt(d) {
  const { rx7600: rx, qcPrep: qc, p100 } = d;
  const qcPct = qc.totalChunks > 0 ? Math.min(100, Math.round((qc.enriched / qc.totalChunks) * 100)) : (qc.moodCount > 0 ? 100 : 0);
  return el("div", { class: "belt" }, [
    stationCard("1. RX 7600", rx.active, rx.pct, `Slices: ${rx.done}/${rx.total} (fail ${rx.failed})`, `Shazam songs: ${rx.shazamCount}`),
    el("div", { class: "arrow", text: "→" }),
    stationCard("2. QC & Prep", qc.enriched > 0 && qc.enriched < qc.totalChunks, qcPct, `Prep: ${qc.enriched}/${qc.totalChunks} chunks`, `Mood: ${qc.moodCount} (${qc.memePulseCount} meme) • Fix: ${qc.hallucinationTasks}`),
    el("div", { class: "arrow", text: "→" }),
    stationCard("3. P100 LM", Boolean(p100.activeChunk), p100.pct, `Chunks: ${p100.done}/${p100.total}${p100.activeChunk ? ` (${p100.activeChunk})` : ""}`, `${p100.model || "LM Studio"} • Stamps: ${p100.stampsCount}`),
  ]);
}

function renderPanel(d) {
  const box = el("div", { class: "panel" });
  if (state.tab === "stamps") {
    const items = d.recentTimestamps || [];
    if (!items.length) box.appendChild(el("div", { class: "meta", text: "No timestamps generated yet." }));
    for (const t of [...items].reverse()) box.appendChild(el("div", { class: "row", text: t }));
  } else if (state.tab === "songs") {
    const songs = d.songs || [];
    if (!songs.length) box.appendChild(el("div", { class: "meta", text: "No Shazam anchors detected yet." }));
    for (const s of songs) {
      const desc = `${fmtOffset(s.offsetMs)} • ${s.title} — ${s.artist}${s.genre ? ` [${s.genre}]` : ""}${s.about ? ` | ${s.about}` : ""}`;
      box.appendChild(el("div", { class: "row", text: desc }));
    }
  } else {
    box.appendChild(el("pre", { text: (d.logTail || []).join("\n") || "No active log lines." }));
  }
  return box;
}

function render() {
  const root = document.getElementById("app");
  if (!state.data) {
    root.textContent = "Waiting for pipeline status...";
    return;
  }
  const d = state.data;
  const nodes = [renderHeader(d), renderBelt(d)];
  if ((d.errors || []).length) {
    nodes.push(el("div", { class: "alert" }, [el("strong", { text: `Warnings / Errors (${d.errors.length}): ` }), el("pre", { text: d.errors.slice(-3).join("\n") })]));
  }
  const tabDefs = [["stamps", `Timestamps (${d.recentTimestamps?.length || 0})`], ["songs", `Songs (${d.songs?.length || 0})`], ["log", "Live Log"]];
  nodes.push(el("div", { class: "tabs" }, tabDefs.map(([id, label]) => el("button", { class: state.tab === id ? "active" : "", text: label, onclick: () => { state.tab = id; render(); } }))));
  nodes.push(renderPanel(d));
  root.replaceChildren(...nodes);
}

async function refreshNow() {
  if (state.loading) return;
  state.loading = true;
  try {
    const res = await app.callServerTool({ name: "get_pipeline_status", arguments: state.workspace ? { workspace: state.workspace } : {} });
    if (res?.structuredContent) {
      state.data = res.structuredContent;
      if (!state.workspace && state.data.workspace) state.workspace = state.data.workspace;
    }
  } catch { /* ignore transient poll errors */ }
  state.loading = false;
  render();
}

function schedulePoll() {
  if (state.timer) clearInterval(state.timer);
  state.timer = state.auto ? setInterval(refreshNow, 3000) : null;
}

function applyCtx(ctx) {
  if (!ctx) return;
  if (ctx.theme) applyDocumentTheme(ctx.theme);
  if (ctx.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
}

app.ontoolinput = ({ arguments: args }) => {
  if (args?.workspace) state.workspace = args.workspace;
};
app.ontoolresult = (result) => {
  if (result?.structuredContent) {
    state.data = result.structuredContent;
    if (!state.workspace && state.data.workspace) state.workspace = state.data.workspace;
    render();
  }
};
app.onhostcontextchanged = applyCtx;

(async () => {
  await app.connect();
  applyCtx(app.getHostContext());
  if (!state.data) await refreshNow();
  schedulePoll();
})();
