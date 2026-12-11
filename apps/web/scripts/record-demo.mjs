#!/usr/bin/env node
/**
 * Records the captioned Chowkidar demo walkthrough with Playwright.
 *
 * It drives a LOCAL stack in demo mode (deterministic, no credentials, no
 * hosted free-tier quota), overlays one caption per scene, and converts the
 * Playwright WebM to H.264 MP4 with ffmpeg. Everything shown is real software
 * running on synthetic pilot data.
 *
 * Prerequisites (from the repo root):
 *   make services-up migrate seed            # fresh deterministic demo data
 *   cd apps/api && PIPELINE_NODE_DELAY_MS=700 uv run uvicorn app.main:app --port 8000
 *   cd apps/web && pnpm build && pnpm exec next start -p 3000
 *
 * Usage (from apps/web):
 *   node scripts/record-demo.mjs [--out ../../docs/assets/demo-walkthrough.mp4]
 *                                [--base http://localhost:3000] [--shots <dir>]
 *
 * --shots writes one PNG per scene instead of recording, to check the script.
 * Re-seed before every recording: the walkthrough records an approval.
 */
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

import { chromium } from "@playwright/test";

const args = Object.fromEntries(
  process.argv.slice(2).reduce((pairs, arg, index, all) => {
    if (arg.startsWith("--")) pairs.push([arg.slice(2), all[index + 1]]);
    return pairs;
  }, []),
);
const BASE = args.base ?? "http://localhost:3000";
const OUT = path.resolve(args.out ?? "../../docs/assets/demo-walkthrough.mp4");
const SHOTS = args.shots ? path.resolve(args.shots) : null;
const SIZE = { width: 1280, height: 720 };

const work = mkdtempSync(path.join(tmpdir(), "chowkidar-demo-"));
const uploadFile = path.join(work, "buyer-coc-update.txt");
writeFileSync(
  uploadFile,
  [
    "Buyer code of conduct update (synthetic demo document)",
    "",
    "Section 4. Chemical traceability",
    "Suppliers must provide batch-level origin declarations for dyes and chemical",
    "auxiliaries used in garments shipped to the United States, and keep them for",
    "five years. Missing declarations require review before shipment.",
  ].join("\n"),
);

/**
 * Draws the caption bar. It is added to <body> only after the page has
 * hydrated (an element injected before hydration breaks React's root), and
 * redrawn after every full navigation from sessionStorage.
 */
const DRAW_CAPTION = (value) => {
  if (value !== undefined) sessionStorage.setItem("demo-caption", value);
  const text = sessionStorage.getItem("demo-caption") ?? "";
  let bar = document.getElementById("demo-caption");
  if (!bar) {
    bar = document.createElement("div");
    bar.id = "demo-caption";
    Object.assign(bar.style, {
      position: "fixed", left: "50%", bottom: "22px", transform: "translateX(-50%)",
      maxWidth: "1080px", padding: "10px 18px", borderRadius: "12px", zIndex: "2147483647",
      background: "rgba(3, 8, 18, 0.88)", border: "1px solid rgba(45, 212, 191, 0.35)",
      color: "#e2f8f4", font: "500 17px/1.4 Inter, system-ui, sans-serif",
      textAlign: "center", pointerEvents: "none", boxShadow: "0 8px 30px rgba(0,0,0,.45)",
    });
    document.body.appendChild(bar);
  }
  bar.textContent = text;
  bar.style.display = text ? "block" : "none";
};

const browser = await chromium.launch();
const context = await browser.newContext({
  viewport: SIZE,
  deviceScaleFactor: 1,
  recordVideo: SHOTS ? undefined : { dir: work, size: SIZE },
});
const page = await context.newPage();
page.setDefaultTimeout(60_000);
let scene = 0;

async function caption(text) {
  await page.evaluate(DRAW_CAPTION, text);
}

async function redraw() {
  await page.evaluate(DRAW_CAPTION, undefined);
}

async function hold(ms) {
  if (!SHOTS) await page.waitForTimeout(ms);
}

async function shot(name) {
  scene += 1;
  if (SHOTS) {
    mkdirSync(SHOTS, { recursive: true });
    await page.screenshot({ path: path.join(SHOTS, `${String(scene).padStart(2, "0")}-${name}.png`) });
  }
}

async function go(route) {
  await page.goto(`${BASE}${route}`, { waitUntil: "networkidle" });
  await page.waitForTimeout(600);
  await redraw();
}

async function smoothScroll(pixels, ms = 1600) {
  const steps = Math.max(1, Math.round(ms / 40));
  for (let i = 0; i < steps; i += 1) {
    await page.mouse.wheel(0, pixels / steps);
    await page.waitForTimeout(40);
  }
}

async function titleCard(heading, lines, ms) {
  await page.setContent(`<!doctype html><html><body style="margin:0;height:100vh;display:flex;
    align-items:center;justify-content:center;background:radial-gradient(circle at 30% 20%,#0f2a3a,#04070f 60%);
    font-family:Inter,system-ui,sans-serif;color:#e2f8f4">
    <div style="max-width:920px;padding:40px">
      <div style="font-size:15px;letter-spacing:.2em;text-transform:uppercase;color:#5eead4">Chowkidar</div>
      <h1 style="font-size:46px;line-height:1.1;margin:14px 0 22px;font-weight:650">${heading}</h1>
      ${lines.map((line) => `<p style="font-size:20px;line-height:1.5;margin:8px 0;color:#b6c6d6">${line}</p>`).join("")}
    </div></body></html>`);
  await shot("title");
  await hold(ms);
}

try {
  // 1. Opening card (0:00)
  await titleCard(
    "See the risk. Approve the fix.",
    [
      "Compliance risk intelligence for Bangladeshi garment exporters.",
      "Regulatory, sanctions and news signals become cited, scored risks with draft fixes that a named human approves.",
      "Synthetic pilot data · not legal advice",
    ],
    6000,
  );

  // 2. Sign in (0:06)
  await go("/login");
  await caption("Four seeded demo roles. Role checks are enforced in the API, not only in the UI.");
  await shot("login");
  await hold(3500);
  await page.getByRole("button", { name: /Rafiq Hasan/ }).click();
  await page.waitForURL("**/dashboard");
  await page.getByRole("button", { name: "Run risk pipeline" }).first().waitFor();
  await page.waitForTimeout(1500);

  // 3. Dashboard and live pipeline (0:12)
  await caption("The dashboard ranks open risks for Padma Apparel, a fictional exporter, from six monitored streams.");
  await shot("dashboard");
  await hold(4500);
  await page.getByRole("button", { name: "Run risk pipeline" }).first().click();
  await page.getByRole("menuitem", { name: "Run with mock models" }).click();
  await caption("Run the LangGraph pipeline. Each node's progress streams live from the API over Server-Sent Events.");
  await page.waitForTimeout(900);
  await shot("pipeline-live");
  await hold(9000);
  await caption("Analytics: a likelihood × severity heat-map, supplier concentration (HHI), anomaly tests and an exposure treemap.");
  await smoothScroll(900, 2200);
  await shot("analytics");
  await hold(5500);
  await smoothScroll(700, 1800);
  await hold(3500);

  // 4. Sources and document upload (0:40)
  await go("/sources");
  await caption("Sources: web portals, the US Federal Register API, GDELT and seven government RSS/Atom feeds. Fallbacks are labelled, never shown as live.");
  await shot("sources");
  await hold(5500);
  await page.getByRole("button", { name: "Upload document" }).first().click();
  await page.locator('input[type="file"]').setInputFiles(uploadFile);
  await caption("Upload evidence no feed carries: the text is extracted, chunked and stored as a signal.");
  await hold(2500);
  await page.getByRole("dialog").getByRole("button", { name: "Upload", exact: true }).click();
  await page.getByText("Evidence chunks").first().waitFor({ timeout: 20000 });
  await shot("upload");
  await hold(4000);
  await page.keyboard.press("Escape");

  // 5. Risk detail with cited evidence (0:55)
  await go("/risks");
  await caption("The risk register: every risk is scored in code and linked to the evidence behind it.");
  await shot("risks");
  await hold(4000);
  // The register renders a desktop table and hidden mobile cards; follow the href.
  const riskHref = await page.locator('a[href^="/risks/"]').filter({ hasText: "ownership match" }).first().getAttribute("href");
  await go(riskHref);
  await caption("A potential UFLPA ownership match. Quotes are verified verbatim against the source before a risk is kept.");
  await shot("risk-detail");
  await hold(5000);
  await smoothScroll(800, 2000);
  await caption("Draft remediation with owners and due dates, plus the full lineage from source to audit event.");
  await hold(5000);

  // 6. Graph (1:15)
  await go("/graph");
  await caption("The supply-chain graph: company, tiered suppliers, risks, obligations and internal policies.");
  await shot("graph");
  await hold(4000);
  const node = page.locator(".react-flow__node").filter({ hasText: "SinoFab" }).first();
  if (await node.count()) await node.click();
  await caption("Select a node to inspect its connections. A relationship is a prompt for review, not a legal conclusion.");
  await hold(4500);

  // 7. Graph RAG search (1:25)
  await go("/search");
  const box = page.getByPlaceholder("Search regulations, circulars, signals…");
  await box.fill("");
  await box.pressSequentially("SinoFab UFLPA ownership", { delay: 45 });
  await box.press("Enter");
  await page.waitForLoadState("networkidle");
  await caption("Graph RAG search returns cited source chunks plus the entities and multi-hop paths that connect them. No generated answer.");
  await page.waitForTimeout(800);
  await shot("search");
  await hold(5500);
  await smoothScroll(600, 1500);
  await hold(3000);

  // 8. Human approval (1:40)
  await go("/approvals");
  await caption("Automation proposes; a human decides. An analyst can read the queue but cannot approve.");
  await shot("approvals-readonly");
  await hold(4000);
  await page.getByRole("button", { name: "Switch to Approver" }).first().click();
  await page.getByRole("button", { name: "Switch to Approver" }).waitFor({ state: "detached" });
  await page.waitForTimeout(800);
  await page.getByRole("button", { name: "Approve", exact: true }).first().click();
  await page
    .getByPlaceholder("Explain the evidence you reviewed and why you are making this decision…")
    .pressSequentially("Reviewed the cited evidence, the owner and the due date; proceed and track it in the register.", { delay: 18 });
  await caption("The approver records a rationale. The decision is written to the append-only audit trail.");
  await shot("approve");
  await hold(1500);
  await page.getByRole("button", { name: "Record approval" }).click();
  await page.waitForTimeout(1200);
  await hold(2500);

  // 9. Audit chain (2:00)
  await go("/audit");
  await caption("The audit trail is admin-only, and the API enforces it.");
  await hold(3000);
  await page.getByRole("button", { name: "Switch to Admin" }).click();
  await page.getByRole("button", { name: "Verify chain" }).first().waitFor();
  await caption("Every material action is SHA-256 hash-chained. One click recomputes the whole chain.");
  await shot("audit");
  await hold(2500);
  await page.getByRole("button", { name: "Verify chain" }).first().click();
  await page.waitForTimeout(1200);
  await hold(4000);

  // 10. Evaluations (2:10)
  await go("/evals");
  await caption("13 golden cases gate releases on extraction, citations, verification, legal-advice wording and priority.");
  await shot("evals");
  await hold(5500);

  // 11. Bengali (2:16)
  await page.context().addCookies([{ name: "NEXT_LOCALE", value: "bn", url: BASE }]);
  await go("/dashboard");
  await caption("The whole console also runs in Bengali, for the merchandisers and compliance staff who use it.");
  await shot("bengali");
  await hold(5000);
  await page.context().addCookies([{ name: "NEXT_LOCALE", value: "en", url: BASE }]);

  // 12. Public docs with live status (2:22)
  await go("/docs");
  await caption("A public /docs page explains the product and shows live, aggregate-only status from the API.");
  await shot("docs");
  await hold(4000);
  await page.locator("#status, [id*=status]").first().scrollIntoViewIfNeeded().catch(() => {});
  await hold(4000);

  // 13. Closing card (2:31)
  await titleCard(
    "Built to be checked",
    [
      "Three read-only MCP servers (risk, evidence, warehouse) used from Claude Code.",
      "Gemini and Groq through LiteLLM, or local Ollama and llama.cpp. Optional Neo4j graph backend.",
      "Live pilot: ch0wkidar.netlify.app · Code: github.com/A7reus/Chowkidar",
      "Synthetic pilot data · compliance risk intelligence, not legal advice",
    ],
    7000,
  );
} finally {
  const video = page.video();
  await context.close();
  await browser.close();
  if (video && !SHOTS) {
    const webm = await video.path();
    mkdirSync(path.dirname(OUT), { recursive: true });
    execFileSync(
      "ffmpeg",
      ["-y", "-loglevel", "error", "-i", webm, "-c:v", "libx264", "-preset", "slow", "-crf", "22",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", OUT],
      { stdio: "inherit" },
    );
    console.log(`Wrote ${OUT}`);
  }
  if (SHOTS) console.log(`Wrote ${readdirSync(SHOTS).length} scene screenshots to ${SHOTS}`);
  rmSync(work, { recursive: true, force: true });
}
