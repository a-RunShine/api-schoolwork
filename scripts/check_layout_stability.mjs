
import { createChrome } from "/Users/sunshine/.claude/skills/oil-ui-pro/scripts/chrome.mjs";

const URL = process.env.DP_URL || "http://127.0.0.1:8765/";
const TOLERANCE = 0;
const VIEWPORTS = [
  { name: "desktop", width: 1440, height: 900, mobile: false },
  { name: "mobile", width: 390, height: 844, mobile: true },
];
const TARGETS = {
  brand: "h1", tabs: ".tabs", card: ".card", textarea: "#manifest-text",
  analyze: "#btn-analyze", clear: "#btn-clear", history: ".history",
  toolbar: "#toolbar", kpis: "#kpis", filters: ".filters", tableMeta: "#table-meta",
  exportJson: "#btn-export-json", tableWrap: ".table-wrap", thead: "table thead",
  rows: "#scan-rows", statusbar: "#statusbar",
};

const browser = createChrome({ prefix: "oil-stability-", label: "stability" });
const wsUrl = await browser.launch();
const ws = new WebSocket(wsUrl);
await new Promise((ok, no) => { ws.onopen = ok; ws.onerror = no; });
let seq = 0; const pending = new Map();
ws.onmessage = (e) => {
  const m = JSON.parse(e.data);
  if (m.id && pending.has(m.id)) { const p = pending.get(m.id); pending.delete(m.id); m.error ? p.no(new Error(m.error.message)) : p.ok(m.result); }
};
const send = (method, params = {}, sessionId) => new Promise((ok, no) => {
  const id = ++seq; pending.set(id, { ok, no });
  ws.send(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }));
});
const { targetId } = await send("Target.createTarget", { url: "about:blank" });
const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
await send("Page.enable", {}, sessionId);
await send("Runtime.enable", {}, sessionId);
const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));

const PROBE = (map) => [
  "(function () {",
  "  var map = " + JSON.stringify(map) + ";",
  "  var res = {};",
  "  for (var key in map) {",
  "    var el = document.querySelector(map[key]);",
  "    if (!el) { res[key] = null; continue; }",
  "    var r = el.getBoundingClientRect();",
  "    var shown = getComputedStyle(el).display !== 'none' && r.width > 0 && r.height > 0;",
  "    res[key] = { shown: shown, x: Math.round(r.x * 10) / 10, y: Math.round((r.y + window.scrollY) * 10) / 10 };",
  "  }",
  "  return res;",
  "})()",
].join("\n");

async function ev(expr) {
  const r = await send("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true }, sessionId);
  if (r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails.exception));
  return r.result.value;
}
async function snap(label) {
  return { label, ...(await ev(PROBE(TARGETS))) };
}

const results = [];
for (const vp of VIEWPORTS) {
  await send("Emulation.setDeviceMetricsOverride", { width: vp.width, height: vp.height, deviceScaleFactor: 1, mobile: vp.mobile }, sessionId);
  await send("Page.navigate", { url: URL }, sessionId);
  await wait(1800);
  const snaps = [];
  snaps.push(await snap("empty"));
  await ev("document.querySelector('#btn-analyze').click()"); await wait(350);
  snaps.push(await snap("error"));
  await ev("document.querySelector('#btn-clear').click()"); await wait(150);
  await ev("document.querySelector('[data-sample=pypi]').click()"); await wait(150);
  await ev("document.querySelector('#btn-analyze').click()"); await wait(80);
  snaps.push(await snap("loading"));
  await wait(5500);
  snaps.push(await snap("loaded"));
  await ev("document.querySelector('tbody tr').click()"); await wait(400);
  snaps.push(await snap("selected"));
  await ev("document.querySelector('[data-filter=risk]').click()"); await wait(350);
  snaps.push(await snap("filter-risk"));
  await ev("document.querySelector('[data-filter=all]').click()"); await wait(300);
  await ev("document.querySelector('.history-item').click()"); await wait(1600);
  snaps.push(await snap("history-load"));
  await ev("document.querySelector('#tab-compare').click()"); await wait(300);
  snaps.push(await snap("cmp-empty"));
  await ev("document.querySelector('[data-preset=pypi-pdf]').click(); document.querySelector('#btn-compare').click()"); await wait(80);
  snaps.push(await snap("cmp-loading"));
  await wait(5500);
  snaps.push(await snap("cmp-done"));
  results.push({ vp, snaps });
}

let failures = 0;
for (const { vp, snaps } of results) {
  const scanStates = snaps.filter((s) => !s.label.startsWith("cmp"));
  const cmpStates = snaps.filter((s) => s.label.startsWith("cmp"));
  console.log("\n=== " + vp.name + " " + vp.width + "x" + vp.height + " ===");
  for (const [group, states] of [["scan", scanStates], ["compare", cmpStates]]) {
    if (!states.length) continue;
    console.log("-- " + group + " tab --");
    for (const k of Object.keys(TARGETS)) {
      const visible = states.filter((s) => s[k] && s[k].shown);
      if (!visible.length) { console.log("  skip  " + k.padEnd(11) + " 全程未显示"); continue; }
      const ys = visible.map((s) => s[k].y);
      const xs = visible.map((s) => s[k].x);
      const dy = Math.max(...ys) - Math.min(...ys);
      const dx = Math.max(...xs) - Math.min(...xs);
      const bad = dy > TOLERANCE || dx > TOLERANCE;
      if (bad) failures++;
      console.log("  " + (bad ? "DRIFT" : "ok   ") + " " + k.padEnd(11) + " y=" + Math.min(...ys) + ".." + Math.max(...ys) +
        " (Δ" + dy.toFixed(1) + ")   x=" + Math.min(...xs) + ".." + Math.max(...xs) + " (Δ" + dx.toFixed(1) + ")" +
        "   [" + visible.map((s) => s.label).join(", ") + "]");
    }
  }
}
console.log("\n" + (failures ? "FAIL: " + failures + " 处坐标漂移" : "PASS: 受测控件在所有状态下坐标一致（容差 " + TOLERANCE + "px）"));
ws.close(); browser.dispose(); process.exit(failures ? 1 : 0);
