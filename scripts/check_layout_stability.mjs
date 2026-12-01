#!/usr/bin/env node
// DepPulse 控制台布局稳定性检查。
//
// 默认连接一个已经跑起来的服务：DP_URL 环境变量，或 http://127.0.0.1:8765/。
// 加 --serve 则自己起 uvicorn（随机空闲端口，等 /api/health 就绪后再测），跑完自动关掉。
// 自起服务时默认用临时数据库并预置固定条数的历史，让每次检查面对同样的页面状态；
// 不加 --serve 时沿用外部服务自己的数据。
//
// 退出码：0 = 全部通过；1 = 有坐标漂移；2 = 环境问题（没 Chrome、服务起不来等）。

import { spawn, spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createServer } from "node:net";
import { basename, join } from "node:path";
import { tmpdir } from "node:os";
import { fileURLToPath } from "node:url";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const TOLERANCE = 0;
const STARTUP_TIMEOUT_MS = 30_000;
// 等扫描/对比出结果的上限：轮询页面稳定信号，不再靠固定等待。
const SETTLE_TIMEOUT_MS = 20_000;
const SETTLE_POLL_MS = 150;
// DESIGN.md §6 要求这些控件常驻；它们任何时候都不显示说明结构坏了，不能算 skip。
const ALWAYS_VISIBLE = ["toolbar", "kpis", "statusbar"];
// 历史扫描面板在移动端的高度取决于记录条数：0 条时是 49px 的空态，有记录时 36px 一条。
// 本机随手留下的扫描会让每次运行的基线都不一样，所以固定一份带 5 条历史的种子库。
const STABILITY_SEED = 5;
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

const USAGE = `用法: node scripts/check_layout_stability.mjs [选项]

选项:
  --serve        自己启动 uv run uvicorn（随机空闲端口），检查完关掉
  --port <n>     配合 --serve 指定端口（默认自动挑一个空闲端口）
  --db <path>    配合 --serve 指定数据库（默认临时库，不读取 DEPPULSE_DB_PATH）
  --seed-db <p>  只生成一份带固定历史记录的数据库然后退出（给 CI 起服务用）
  -h, --help     显示本帮助

不加 --serve 时连接 DP_URL（默认 http://127.0.0.1:8765/）。
退出码: 0 通过, 1 有漂移, 2 环境问题。`;

const options = parseArgs(process.argv.slice(2));
if (options.help) {
  console.log(USAGE);
  process.exit(0);
}
if (options.seedDb) {
  seedScratchDb(options.seedDb);
  console.log("已生成布局检查数据库: " + options.seedDb + "（" + STABILITY_SEED + " 条历史记录）");
  process.exit(0);
}

let server = null;
let chrome = null;

function parseArgs(argv) {
  const parsed = {
    serve: false,
    port: null,
    // --serve 默认永远用临时库；只有在命令行显式给 --db 时才用指定库，
    // 否则本机的 DEPPULSE_DB_PATH 会让检查往真库里写记录。
    db: null,
    seedDb: null,
    help: false,
    url: process.env.DP_URL || "http://127.0.0.1:8765/",
  };
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === "--serve") parsed.serve = true;
    else if (arg === "--port") parsed.port = Number(argv[++i]);
    else if (arg.startsWith("--port=")) parsed.port = Number(arg.slice("--port=".length));
    else if (arg === "--db") parsed.db = argv[++i] ?? "";
    else if (arg.startsWith("--db=")) parsed.db = arg.slice("--db=".length);
    else if (arg === "--seed-db") parsed.seedDb = argv[++i] ?? "";
    else if (arg.startsWith("--seed-db=")) parsed.seedDb = arg.slice("--seed-db=".length);
    else if (arg === "-h" || arg === "--help") parsed.help = true;
    else {
      console.error("未知参数: " + arg + "\n\n" + USAGE);
      process.exit(2);
    }
  }
  if (parsed.port !== null && (!Number.isInteger(parsed.port) || parsed.port < 0 || parsed.port > 65535)) {
    console.error("--port 需要 0-65535 的整数。");
    process.exit(2);
  }
  if (parsed.db === "" || parsed.seedDb === "") {
    console.error("--db 和 --seed-db 都需要一个数据库路径。");
    process.exit(2);
  }
  return parsed;
}

const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));

// 先 listen(0) 让系统分配端口再立刻释放，比解析 uvicorn --port 0 的日志稳。
function findFreePort() {
  return new Promise((resolve, reject) => {
    const probe = createServer();
    probe.unref();
    probe.once("error", reject);
    probe.listen(0, "127.0.0.1", () => {
      const { port } = probe.address();
      probe.close(() => resolve(port));
    });
  });
}

// 显式给了 --port 时先确认它真的空着：否则外面那个服务会替我们回 200，
// 检查对象就不是我们刚起的这份代码了。
function assertPortFree(port) {
  return new Promise((resolve, reject) => {
    const probe = createServer();
    probe.unref();
    probe.once("error", (error) => {
      reject(error.code === "EADDRINUSE" ? new Error("端口 " + port + " 已被占用，换一个或去掉 --port 让脚本自选") : error);
    });
    probe.listen(port, "127.0.0.1", () => probe.close(() => resolve()));
  });
}

function startServer(port, dbPath) {
  const env = { ...process.env };
  delete env.GITHUB_TOKEN; // 布局检查只看界面，固定用匿名模式，避免本机令牌改变页面状态
  if (dbPath) env.DEPPULSE_DB_PATH = dbPath;
  const child = spawn(
    "uv",
    ["run", "uvicorn", "deppulse.app:app", "--host", "127.0.0.1", "--port", String(port)],
    { cwd: ROOT, detached: true, stdio: ["ignore", "pipe", "pipe"], env },
  );
  const chunks = [];
  const collect = (data) => {
    chunks.push(String(data));
    if (chunks.length > 200) chunks.shift();
  };
  child.stdout.on("data", collect);
  child.stderr.on("data", collect);
  let exited = null;
  child.on("error", (error) => { exited = { code: null, signal: null, error }; });
  child.on("exit", (code, signal) => { exited = { code, signal }; });
  return {
    child,
    get exited() { return exited; },
    log() {
      const text = chunks.join("").trim();
      return text ? text.slice(-4000) : "(服务没有输出)";
    },
  };
}

// detached 让 uv 自成一个进程组，按组杀才不会留下 uvicorn 孤儿进程。
function killServer(signal) {
  const child = server && server.child;
  if (!child || child.exitCode !== null || child.signalCode !== null) return;
  try {
    process.kill(-child.pid, signal);
  } catch {
    try { child.kill(signal); } catch { /* 已经退出 */ }
  }
}

async function stopServer() {
  const child = server && server.child;
  if (!child || child.exitCode !== null || child.signalCode !== null) return;
  killServer("SIGTERM");
  await new Promise((resolve) => {
    const timer = setTimeout(() => { killServer("SIGKILL"); resolve(); }, 5000);
    child.once("exit", () => { clearTimeout(timer); resolve(); });
  });
}

async function waitForHealth(target, port) {
  const healthUrl = "http://127.0.0.1:" + port + "/api/health";
  const deadline = Date.now() + STARTUP_TIMEOUT_MS;
  while (Date.now() < deadline) {
    if (target.exited) {
      const reason = target.exited.error ? target.exited.error.message : "code=" + target.exited.code;
      throw new Error("服务进程提前退出（" + reason + "）\n" + target.log());
    }
    try {
      const response = await fetch(healthUrl, { signal: AbortSignal.timeout(2000) });
      if (response.ok) return "http://127.0.0.1:" + port + "/";
    } catch { /* 还没起来，继续等 */ }
    await wait(250);
  }
  throw new Error(STARTUP_TIMEOUT_MS / 1000 + " 秒内 " + healthUrl + " 仍未就绪\n" + target.log());
}

function findChrome() {
  const fromEnv = process.env.CHROME_PATH;
  if (fromEnv && existsSync(fromEnv)) return fromEnv;
  const candidates = {
    darwin: [
      "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
      "/Applications/Chromium.app/Contents/MacOS/Chromium",
      "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    ],
    win32: [
      `${process.env["PROGRAMFILES"]}\\Google\\Chrome\\Application\\chrome.exe`,
      `${process.env["PROGRAMFILES(X86)"]}\\Google\\Chrome\\Application\\chrome.exe`,
      `${process.env["LOCALAPPDATA"]}\\Google\\Chrome\\Application\\chrome.exe`,
      `${process.env["PROGRAMFILES(X86)"]}\\Microsoft\\Edge\\Application\\msedge.exe`,
      `${process.env["PROGRAMFILES"]}\\Microsoft\\Edge\\Application\\msedge.exe`,
    ],
    linux: [
      "/usr/bin/google-chrome",
      "/usr/bin/google-chrome-stable",
      "/usr/bin/chromium",
      "/usr/bin/chromium-browser",
      "/snap/bin/chromium",
    ],
  }[process.platform] || [];
  for (const candidate of candidates) if (candidate && existsSync(candidate)) return candidate;
  for (const name of ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge"]) {
    const found = spawnSync(process.platform === "win32" ? "where.exe" : "which", [name], { encoding: "utf8" });
    if (found.status === 0 && found.stdout.trim()) return found.stdout.trim().split(/\r?\n/)[0];
  }
  throw new Error("没找到 Chrome / Chromium / Edge；装一个，或用 CHROME_PATH 指定可执行文件路径。");
}

function killProfileProcesses(profile) {
  const name = basename(profile);
  for (let pass = 0; pass < 2; pass++) {
    const listed = spawnSync("ps", ["-axww", "-o", "pid=,command="], { encoding: "utf8", timeout: 10000 });
    const pids = (listed.stdout || "")
      .split("\n")
      .filter((line) => line.includes(name))
      .map((line) => Number(line.trim().split(/\s+/)[0]))
      .filter((pid) => pid && pid !== process.pid);
    if (!pids.length) return;
    for (const pid of pids) { try { process.kill(pid, "SIGKILL"); } catch { /* 已退出 */ } }
  }
}

function createChrome() {
  const chromePath = findChrome();
  const profile = mkdtempSync(join(tmpdir(), "deppulse-stability-"));
  const args = [
    "--headless=new",
    "--enable-unsafe-swiftshader",
    "--remote-debugging-port=0",
    `--user-data-dir=${profile}`,
    "--no-first-run",
    "--no-default-browser-check",
    "--use-mock-keychain",
    "--password-store=basic",
    "--hide-scrollbars",
    "--mute-audio",
    "--disable-extensions",
  ];
  // CI 容器与 root 用户下 Chrome 的沙箱常常直接拒绝启动；临时 profile 无所谓隔离。
  if (process.env.CI || (typeof process.getuid === "function" && process.getuid() === 0)) args.push("--no-sandbox");
  args.push("about:blank");
  const proc = spawn(chromePath, args, { stdio: ["ignore", "ignore", "pipe"] });

  const wsUrl = new Promise((resolve, reject) => {
    let settled = false;
    const portFile = join(profile, "DevToolsActivePort");
    const readPortFile = () => {
      try {
        const [port, path] = readFileSync(portFile, "utf8").split("\n").map((line) => line.trim());
        return /^\d+$/.test(port) && path?.startsWith("/devtools/browser/") ? "ws://127.0.0.1:" + port + path : null;
      } catch { return null; }
    };
    const poll = setInterval(() => { const found = readPortFile(); if (found) finish(null, found); }, 100);
    const timeout = setTimeout(() => finish(new Error("Chrome 启动超时（45 秒）")), 45000);
    let exitTimer = null;
    const onData = (chunk) => {
      const match = String(chunk).match(/DevTools listening on (ws:\/\/\S+)/);
      if (match) finish(null, match[1]);
    };
    const onError = (error) => finish(error);
    // 有的 Chrome 版本会把自己交给另一个进程后立刻退出，此时端口文件稍后才出现。
    const onExit = () => { exitTimer = setTimeout(() => finish(new Error("Chrome 启动后立即退出")), 10000); };
    function finish(error, url) {
      if (settled) return;
      settled = true;
      clearInterval(poll);
      clearTimeout(timeout);
      clearTimeout(exitTimer);
      proc.stderr.off("data", onData);
      proc.off("error", onError);
      proc.off("exit", onExit);
      error ? reject(error) : resolve(url);
    }
    proc.stderr.on("data", onData);
    proc.once("error", onError);
    proc.once("exit", onExit);
  });

  return {
    wsUrl,
    dispose() {
      try { proc.kill("SIGKILL"); } catch { /* 已退出 */ }
      killProfileProcesses(profile);
      try { rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 }); } catch { /* 留给系统清理 */ }
    },
  };
}

// 自起服务默认用临时库，并预先放好固定条数的历史，让每次检查面对同样的页面状态。
function seedScratchDb(dbPath) {
  const script = [
    "import uuid",
    "from datetime import datetime, timedelta, timezone",
    "from deppulse.models import ManifestScanResult",
    "from deppulse.storage import DepPulseStore",
    "store = DepPulseStore(" + JSON.stringify(dbPath) + ")",
    "now = datetime.now(timezone.utc)",
    "for index in range(" + STABILITY_SEED + "):",
    "    created = now - timedelta(minutes=index + 1)",
    "    store.save_scan(ManifestScanResult(",
    '        scan_id=uuid.uuid4().hex,',
    '        manifest_type="requirements.txt",',
    "        filename=None,",
    '        ecosystem="pypi",',
    "        created_at=created,",
    "        assessed_at=created,",
    "        items=[],",
    "        quota=None,",
    "    ))",
    "print(len(store.list_scans(limit=100)))",
  ].join("\n");
  const seeded = spawnSync(process.env.UV || "uv", ["run", "python", "-c", script], {
    cwd: ROOT,
    encoding: "utf8",
  });
  if (seeded.status !== 0) {
    const detail = (seeded.stderr || seeded.stdout || "").trim() || "退出码 " + seeded.status;
    throw new Error("临时数据库写入种子数据失败：" + detail);
  }
  return seeded.stdout.trim();
}

let scratchDirectory = null;

async function defaultScratchDb() {
  scratchDirectory = mkdtempSync(join(tmpdir(), "deppulse-layout-db-"));
  const dbPath = join(scratchDirectory, "stability.db");
  seedScratchDb(dbPath);
  return dbPath;
}

// 自建临时库用完就删；显式 --db 给的路径一律不碰。
function removeScratchDb() {
  if (!scratchDirectory) return;
  try { rmSync(scratchDirectory, { recursive: true, force: true }); } catch { /* 留给系统清理 */ }
  scratchDirectory = null;
}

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

async function main() {
  if (typeof WebSocket === "undefined") {
    throw new Error("当前 Node 没有内置 WebSocket（需要 Node 22 及以上）。");
  }

  let url = options.url;
  if (options.serve) {
    let port;
    if (options.port === null || options.port === 0) {
      port = await findFreePort();
    } else {
      await assertPortFree(options.port);
      port = options.port;
    }
    const dbPath = options.db || await defaultScratchDb();
    server = startServer(port, dbPath);
    url = await waitForHealth(server, port);
    console.log("已启动服务: " + url + "  (uv pid " + server.child.pid + ", 数据库 " + dbPath + ")");
  } else {
    console.log("使用已有服务: " + url);
  }

  const chromeSession = createChrome();
  chrome = chromeSession;
  const wsUrl = await chromeSession.wsUrl;
  const ws = new WebSocket(wsUrl);
  await new Promise((ok, no) => { ws.onopen = ok; ws.onerror = no; });

  let seq = 0;
  const pending = new Map();
  ws.onmessage = (event) => {
    const message = JSON.parse(event.data);
    if (message.id && pending.has(message.id)) {
      const job = pending.get(message.id);
      pending.delete(message.id);
      message.error ? job.no(new Error(message.error.message)) : job.ok(message.result);
    }
  };
  const send = (method, params = {}, sessionId) => new Promise((ok, no) => {
    const id = ++seq;
    pending.set(id, { ok, no });
    ws.send(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }));
  });

  const { targetId } = await send("Target.createTarget", { url: "about:blank" });
  const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
  await send("Page.enable", {}, sessionId);
  await send("Runtime.enable", {}, sessionId);

  async function ev(expression) {
    const result = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true }, sessionId);
    if (result.exceptionDetails) throw new Error(JSON.stringify(result.exceptionDetails.exception));
    return result.result.value;
  }
  // 等真实稳定信号，而不是拍脑袋的固定等待：扫描看 #scan-rows 有行；对比看结果表出现。
  // 两者都要求页面上没有 .spinner（加载中按钮里会挂一个）。超时就把当时的页面状态打出来再 FAIL。
  const settle = async (kind, label) => {
    const ready = kind === "scan"
      ? "document.querySelectorAll('#scan-rows tr').length > 0"
      : "document.querySelector('#compare-result table') !== null";
    const probe = "[" + ready + ", document.querySelectorAll('.spinner').length === 0]";
    const deadline = Date.now() + SETTLE_TIMEOUT_MS;
    while (Date.now() < deadline) {
      const [hasResult, noSpinner] = await ev("JSON.stringify(" + probe + ")").then(JSON.parse);
      if (hasResult && noSpinner) return;
      await wait(SETTLE_POLL_MS);
    }
    const state = await ev(`JSON.stringify({
      spinners: document.querySelectorAll('.spinner').length,
      scanRows: document.querySelectorAll('#scan-rows tr').length,
      compareTable: document.querySelector('#compare-result table') !== null,
      scanMeta: (document.querySelector('#scan-meta') || {}).textContent || '',
      quota: (document.querySelector('#quota-text') || {}).textContent || '',
      health: (document.querySelector('#health-text') || {}).textContent || ''
    })`).then(JSON.parse);
    // 页面一直等不到结果 = 检查失败（退出码 1），不是环境问题（退出码 2）。
    const error = new Error(SETTLE_TIMEOUT_MS / 1000 + " 秒内页面没有进入稳定态（" + label + "）：" +
      JSON.stringify(state));
    error.layoutFailure = true;
    throw error;
  };
  const snap = async (label) => ({ label, ...(await ev(PROBE(TARGETS))) });

  const results = [];
  for (const viewport of VIEWPORTS) {
    await send("Emulation.setDeviceMetricsOverride", { width: viewport.width, height: viewport.height, deviceScaleFactor: 1, mobile: viewport.mobile }, sessionId);
    await send("Page.navigate", { url }, sessionId);
    await wait(1800);
    const snaps = [];
    snaps.push(await snap("empty"));
    await ev("document.querySelector('#btn-analyze').click()"); await wait(350);
    snaps.push(await snap("error"));
    await ev("document.querySelector('#btn-clear').click()"); await wait(150);
    await ev("document.querySelector('[data-sample=pypi]').click()"); await wait(150);
    await ev("document.querySelector('#btn-analyze').click()"); await wait(80);
    snaps.push(await snap("loading"));
    await settle("scan", "scan loaded");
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
    await settle("compare", "compare done");
    snaps.push(await snap("cmp-done"));
    results.push({ viewport, snaps });
  }

  let failures = 0;
  for (const { viewport, snaps } of results) {
    const scanStates = snaps.filter((state) => !state.label.startsWith("cmp"));
    const cmpStates = snaps.filter((state) => state.label.startsWith("cmp"));
    console.log("\n=== " + viewport.name + " " + viewport.width + "x" + viewport.height + " ===");
    for (const [group, states] of [["scan", scanStates], ["compare", cmpStates]]) {
      if (!states.length) continue;
      console.log("-- " + group + " tab --");
      for (const key of Object.keys(TARGETS)) {
        const visible = states.filter((state) => state[key] && state[key].shown);
        const always = ALWAYS_VISIBLE.includes(key);
        // 常驻控件只看扫描 tab：对比 tab 本来就不挂载左侧扫描面板，那里不显示是设计如此。
        const mustShow = always && group === "scan";
        if (!visible.length) {
          if (mustShow) {
            // 常驻控件全程没出现就是结构坏了，不能记成 skip 让检查假绿。
            failures++;
            console.log("  MISSING " + key.padEnd(11) + " 全程未显示（DESIGN.md 要求常驻）");
          } else {
            console.log("  skip  " + key.padEnd(11) + " 全程未显示（非常驻控件，本组状态里本就不渲染）");
          }
          continue;
        }
        const ys = visible.map((state) => state[key].y);
        const xs = visible.map((state) => state[key].x);
        const dy = Math.max(...ys) - Math.min(...ys);
        const dx = Math.max(...xs) - Math.min(...xs);
        const bad = dy > TOLERANCE || dx > TOLERANCE;
        if (bad) failures++;
        console.log("  " + (bad ? "DRIFT" : "ok   ") + " " + key.padEnd(11) + " y=" + Math.min(...ys) + ".." + Math.max(...ys) +
          " (Δ" + dy.toFixed(1) + ")   x=" + Math.min(...xs) + ".." + Math.max(...xs) + " (Δ" + dx.toFixed(1) + ")" +
          "   [" + visible.map((state) => state.label).join(", ") + "]");
      }
    }
  }
  const summary = failures
    ? "FAIL: " + failures + " 处问题（坐标漂移或常驻控件缺失）"
    : "PASS: 受测控件在所有状态下坐标一致（容差 " + TOLERANCE + "px）";
  console.log("\n" + summary);

  ws.close();
  chromeSession.dispose();
  chrome = null;
  await stopServer();
  removeScratchDb();
  process.exit(failures ? 1 : 0);
}

function shutdown(code) {
  killServer("SIGTERM");
  const child = server && server.child;
  if (!child || child.exitCode !== null || child.signalCode !== null) process.exit(code);
  const timer = setTimeout(() => { killServer("SIGKILL"); process.exit(code); }, 1500);
  child.once("exit", () => { clearTimeout(timer); process.exit(code); });
}

process.on("exit", () => {
  killServer("SIGKILL");
  try { chrome?.dispose(); } catch { /* 退出阶段不报错 */ }
  removeScratchDb();
});
process.on("SIGINT", () => shutdown(130));
process.on("SIGTERM", () => shutdown(143));

main().catch(async (error) => {
  console.error("\n" + (error && error.layoutFailure ? "FAIL: " : "ERROR: ") +
    (error && error.message ? error.message : error));
  try { await stopServer(); } catch { /* 尽力而为 */ }
  try { chrome?.dispose(); } catch { /* 尽力而为 */ }
  process.exit(error && error.layoutFailure ? 1 : 2);
});
