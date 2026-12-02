import fs from "node:fs";
import path from "node:path";
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { RESOURCE_MIME_TYPE, registerAppResource, registerAppTool } from "@modelcontextprotocol/ext-apps/server";
import { z } from "zod";
import { readPipelineStatus } from "./telemetry.mjs";

const APP_URI = "ui://anibon-pipeline/app.html";
const HTML_PATH = path.join(import.meta.dirname, "dist", "app.html");

const PANE_META = {
  ui: { resourceUri: APP_URI },
  "com.google.antigravity/ui": {
    entrypoints: [
      { type: "aux_pane", title: "Anibon Pipeline" },
      { type: "global", title: "Anibon Pipeline" },
    ],
  },
};

function formatSummary(data) {
  const { rx7600: rx, qcPrep: qc, p100 } = data;
  return (
    `Workspace: ${data.workspace || "(none)"}\n` +
    `RX7600: ${rx.done}/${rx.total} slices (${rx.pct}%, fail=${rx.failed}, songs=${rx.shazamCount})\n` +
    `QC/Prep: ${qc.enriched}/${qc.totalChunks} chunks (mood=${qc.moodCount}, hallucination_tasks=${qc.hallucinationTasks})\n` +
    `P100: ${p100.done}/${p100.total} chunks (${p100.pct}%, stamps=${p100.stampsCount})`
  );
}

const server = new McpServer({ name: "anibon-pipeline", version: "1.0.0" });

registerAppResource(
  server,
  "Anibon Pipeline UI",
  APP_URI,
  { _meta: { ui: { prefersBorder: false } } },
  async () => ({
    contents: [
      {
        uri: APP_URI,
        mimeType: RESOURCE_MIME_TYPE,
        text: fs.existsSync(HTML_PATH) ? fs.readFileSync(HTML_PATH, "utf8") : "<p>Build missing: run npm run build</p>",
      },
    ],
  }),
);

registerAppTool(
  server,
  "open_pipeline_monitor",
  {
    title: "Anibon Pipeline",
    description: "Open the live 3-station conveyor monitor (RX7600 -> QC/Prep -> P100) in the side pane.",
    inputSchema: { workspace: z.string().optional() },
    _meta: PANE_META,
  },
  async ({ workspace } = {}) => {
    const data = readPipelineStatus(workspace || "");
    return { content: [{ type: "text", text: formatSummary(data) }], structuredContent: data };
  },
);

registerAppTool(
  server,
  "get_pipeline_status",
  {
    title: "Get Pipeline Status",
    description: "Fetch live conveyor metrics for the Anibon Pipeline UI.",
    inputSchema: { workspace: z.string().optional() },
    _meta: { ui: { visibility: ["app"] } },
  },
  async ({ workspace } = {}) => {
    const data = readPipelineStatus(workspace || "");
    return { content: [{ type: "text", text: formatSummary(data) }], structuredContent: data };
  },
);

const transport = new StdioServerTransport();
await server.connect(transport);
