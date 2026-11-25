#!/usr/bin/env python3
"""生成 RepoPulse 的 HTML 原型（单文件，可直接双击打开）。

数据策略：优先实时调用 GitHub 公开接口；失败时回退到内嵌的真实快照
（来自 data/demo_repos.json，抓取时间写在页面底部）。

视觉规范遵循工作区 AGENTS.md：纯平面、无渐变与阴影、CSS 变量、
两套中性色、Tabler 描边图标、不用 emoji、标题只用 400/500 两个字重。
"""
import json
from pathlib import Path

BUILD = Path(__file__).resolve().parent.parent
DATA = BUILD / "data"
OUT = BUILD / "dist"

demo = json.loads((DATA / "demo_repos.json").read_text(encoding="utf-8"))

# 精简后内嵌，避免 HTML 过大（周序列用于画迷你趋势）
slim = []
for r in demo["repos"]:
    slim.append({
        "id": r["id"],
        "full_name": r["full_name"],
        "description": r["description"],
        "language": r["language"],
        "stars": r["stargazers_count"],
        "forks": r["forks_count"],
        "open_issues_count": r["open_issues_count"],
        "archived": r["archived"],
        "has_issues": r["has_issues"],
        "pushed_at": r["pushed_at"],
        "commits_year": r["commits_year"],
        "commits_4w": r["commits_4w"],
        "closure_rate": r["closure_rate"],
        "issue_open": r["issue_open"],
        "issue_closed": r["issue_closed"],
        "weeks": r["weeks"][-26:],
    })

DEMO_JSON = json.dumps(slim, ensure_ascii=False, separators=(",", ":"))
FETCHED = demo["fetched_at"]

HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>RepoPulse — 仓库健康度评估</title>
<style>
:root {
  --surface-2: #ffffff;
  --surface-1: #fafbfc;
  --surface-0: #ffffff;
  --text-primary: #1d2129;
  --text-secondary: #5b6472;
  --text-muted: #8b93a1;
  --border: #e3e6ea;
  --border-strong: #c8ced8;
  --accent: #2f6fa8;
  --bg-accent: #f2f7fc;
  --border-accent: #8fb3d9;
  --success: #0a7d33;
  --bg-success: #f0f9f2;
  --warning: #8a5a00;
  --bg-warning: #fdf8ec;
  --danger: #b3261e;
  --bg-danger: #fdf2f1;
  --font-sans: "PingFang SC", "Helvetica Neue", -apple-system, sans-serif;
  --font-mono: "SF Mono", Menlo, Consolas, monospace;
  --radius: 8px;
}
@media (prefers-color-scheme: dark) {
  :root {
    --surface-2: #16181d;
    --surface-1: #1b1e24;
    --surface-0: #101216;
    --text-primary: #e6e8ec;
    --text-secondary: #a4acb9;
    --text-muted: #7b8494;
    --border: #2a2f38;
    --border-strong: #3c434f;
    --accent: #7fb0e0;
    --bg-accent: #16202b;
    --border-accent: #34526f;
    --success: #6fcf97;
    --bg-success: #12251a;
    --warning: #e2b866;
    --bg-warning: #241f12;
    --danger: #e8837c;
    --bg-danger: #241514;
  }
}
* { margin: 0; padding: 0; box-sizing: border-box; }
body {
  font-family: var(--font-sans);
  background: var(--surface-0);
  color: var(--text-primary);
  font-size: 16px;
  line-height: 1.7;
  -webkit-font-smoothing: antialiased;
}
.page { max-width: 880px; margin: 0 auto; padding: 2.5rem 1.5rem 4rem; }

header { margin-bottom: 2rem; }
.brand { display: flex; align-items: baseline; gap: 10px; }
.brand h1 { font-size: 22px; font-weight: 500; letter-spacing: -0.01em; }
.brand .en {
  font-family: var(--font-mono);
  font-size: 11px; color: var(--text-muted);
  letter-spacing: 0.12em; text-transform: uppercase;
}
.tagline { color: var(--text-secondary); font-size: 15px; margin-top: 6px; }

.search-row { display: flex; gap: 10px; margin: 1.75rem 0 0.75rem; }
.search-wrap { position: relative; flex: 1; }
.search-wrap .ic { position: absolute; left: 13px; top: 12px; color: var(--text-muted); z-index: 2; }

input[type="text"] {
  width: 100%; height: 40px; padding: 0 12px 0 38px;
  font-family: var(--font-sans); font-size: 15px;
  color: var(--text-primary); background: var(--surface-2);
  border: 0.5px solid var(--border); border-radius: var(--radius);
  outline: none;
}
input[type="text"]:focus {
  border-color: var(--border-accent);
  box-shadow: 0 0 0 3px var(--bg-accent);
}
button {
  height: 40px; padding: 0 18px; font-family: var(--font-sans);
  font-size: 15px; font-weight: 400; cursor: pointer;
  color: var(--text-primary); background: var(--surface-2);
  border: 0.5px solid var(--border-strong); border-radius: var(--radius);
}
button:hover { background: var(--surface-1); }
button:disabled { opacity: 0.5; cursor: default; }

.mode-panel {
  border: 0.5px solid var(--border); border-radius: 12px;
  background: var(--surface-1); padding: 1rem 1.15rem; margin: 1.25rem 0 0;
}
.mode-tabs { display: flex; gap: 6px; }
.mode-tab {
  display: inline-flex; align-items: center; gap: 6px;
  height: 32px; padding: 0 14px; font-size: 14px; cursor: pointer;
  font-family: var(--font-sans); color: var(--text-secondary);
  background: transparent; border: 0.5px solid transparent;
  border-radius: 999px;
}
.mode-tab[aria-selected="true"] {
  color: var(--text-primary); background: var(--surface-2);
  border-color: var(--border-strong);
}
.mode-tab .dot { width: 6px; height: 6px; border-radius: 50%; background: currentColor; opacity: .55; }
.mode-tab[aria-selected="true"] .dot { opacity: 1; }
.mode-body { margin-top: 0.85rem; }
.token-row { display: flex; gap: 8px; align-items: center; }
.token-row input {
  flex: 1; height: 36px; padding: 0 12px; font-family: var(--font-mono);
  font-size: 13px; letter-spacing: 0.02em;
  color: var(--text-primary); background: var(--surface-2);
  border: 0.5px solid var(--border); border-radius: var(--radius); outline: none;
}
.token-row input:focus { border-color: var(--border-accent); box-shadow: 0 0 0 3px var(--bg-accent); }
.token-row button { height: 36px; padding: 0 14px; font-size: 14px; }
.mode-explain { font-size: 13px; color: var(--text-secondary); line-height: 1.65; margin-top: 0.7rem; }
.mode-warn {
  display: flex; gap: 8px; align-items: flex-start;
  margin-top: 0.7rem; padding: 0.6rem 0.75rem;
  font-size: 12.5px; line-height: 1.6;
  color: var(--warning); background: var(--bg-warning);
  border: 0.5px solid var(--warning); border-radius: var(--radius);
}
.mode-warn .ic { margin-top: 2px; }
.quotabar {
  display: flex; flex-wrap: wrap; gap: 16px; align-items: center;
  margin-top: 0.85rem; padding-top: 0.8rem;
  border-top: 0.5px dashed var(--border);
  font-size: 12.5px; color: var(--text-secondary);
  font-variant-numeric: tabular-nums;
}
.quotabar b { font-weight: 500; color: var(--text-primary); }
.quotabar .tag {
  font-size: 11px; padding: 1px 7px; border-radius: 999px;
  border: 0.5px solid var(--border); color: var(--text-muted);
}
.presets { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 2rem; }
.chip {
  padding: 4px 11px; font-size: 13px; cursor: pointer;
  font-family: var(--font-mono);
  color: var(--text-secondary); background: var(--surface-2);
  border: 0.5px solid var(--border); border-radius: 999px;
}
.chip:hover { border-color: var(--border-strong); color: var(--text-primary); }

.card {
  background: var(--surface-2);
  border: 0.5px solid var(--border);
  border-radius: 12px;
  padding: 1.5rem 1.5rem;
  margin-bottom: 1rem;
}
.card-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.repo-name { font-family: var(--font-mono); font-size: 15px; font-weight: 500; }
.repo-desc { color: var(--text-secondary); font-size: 14px; margin-top: 6px; }
.meta { display: flex; flex-wrap: wrap; gap: 14px; margin-top: 10px;
        font-size: 13px; color: var(--text-muted); }
.meta span { display: inline-flex; align-items: center; gap: 5px; }
.ic { flex: 0 0 auto; opacity: .8; }

.verdict { display: flex; gap: 1.75rem; align-items: center; margin: 1.5rem 0 0; }
.ring-wrap { position: relative; width: 128px; height: 128px; flex: 0 0 auto; }
.ring-num {
  position: absolute; inset: 0; display: flex; flex-direction: column;
  align-items: center; justify-content: center;
}
.ring-num .v { font-size: 30px; font-weight: 500; line-height: 1.1;
               font-variant-numeric: tabular-nums; }
.ring-num .u { font-size: 11px; color: var(--text-muted); margin-top: 2px; }
.ring-empty {
  position: absolute; inset: 0; display: flex; flex-direction: column;
  align-items: center; justify-content: center;
  border: 1.5px dashed var(--border-strong); border-radius: 50%;
}
.ring-empty .v { font-size: 26px; color: var(--text-muted); }
.ring-empty .u { font-size: 11px; color: var(--text-muted); margin-top: 2px; }

.grade { font-size: 19px; font-weight: 500; }
.grade-note { font-size: 14px; color: var(--text-secondary); margin-top: 4px; max-width: 30ch; }
.badge {
  display: inline-flex; align-items: center; gap: 5px;
  padding: 2px 10px; font-size: 12px;
  border-radius: 999px; border: 0.5px solid var(--border);
  color: var(--text-secondary); background: var(--surface-1);
}
.badge::before { content:""; width:6px; height:6px; border-radius:50%;
                 background: currentColor; flex:0 0 auto; }
.badge.warn { color: var(--warning); background: var(--bg-warning);
              border-color: var(--warning); }
.badge.bad { color: var(--danger); background: var(--bg-danger);
             border-color: var(--danger); }

.dims { display: grid; grid-template-columns: repeat(auto-fit, minmax(110px, 1fr));
        gap: 0.75rem; margin-top: 1.5rem; }
.dim { border: 0.5px solid var(--border); border-radius: var(--radius);
       padding: 0.8rem 0.9rem; background: var(--surface-1); }
.dim .k { font-size: 12.5px; color: var(--text-secondary); }
.dim .val { font-size: 20px; font-weight: 500; margin-top: 2px;
            font-variant-numeric: tabular-nums; }
.dim .sub { font-size: 11.5px; color: var(--text-muted); margin-top: 1px; }
.dim.missing { border-style: dashed; }
.dim.missing .val { color: var(--text-muted); font-size: 15px; }

.bars { margin-top: 1.25rem; }
.bar-row { display: flex; align-items: center; gap: 10px; margin: 9px 0; }
.bar-lab { font-size: 12.5px; color: var(--text-secondary); width: 62px; flex: 0 0 auto; }
.bar-track { display: block; flex: 1; height: 8px; background: var(--border);
             border-radius: 999px; overflow: hidden; }
.bar-fill { display: block; height: 8px; background: var(--accent);
            border-radius: 999px; }
.bar-row:nth-child(1) .bar-fill { background: var(--accent); }
.bar-val { font-size: 12px; color: var(--text-muted); width: 34px; text-align: right;
           font-variant-numeric: tabular-nums; flex: 0 0 auto; }

.spark { margin-top: 1.25rem; }
.spark-head { font-size: 12.5px; color: var(--text-secondary); margin-bottom: 6px; }
.spark svg { display: block; width: 100%; height: 44px; }

.section-title { font-size: 16px; font-weight: 500; margin: 2rem 0 0.75rem; }
.hint { font-size: 13px; color: var(--text-muted); margin-top: 0.5rem; }
.err {
  border: 0.5px solid var(--danger); background: var(--bg-danger);
  color: var(--danger); border-radius: var(--radius);
  padding: 0.9rem 1.1rem; font-size: 14px;
}
.skeleton { height: 12px; background: var(--surface-1); border-radius: 4px;
            animation: pulse 1.4s ease-in-out infinite; margin: 8px 0; }
@keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.45; } }
footer { margin-top: 2.5rem; padding-top: 1.25rem; border-top: 0.5px solid var(--border);
         font-size: 12.5px; color: var(--text-muted); line-height: 1.8; }
footer code { font-family: var(--font-mono); font-size: 12px; }
.live-dot { display: inline-block; width: 6px; height: 6px; border-radius: 50%;
            background: var(--success); margin-right: 5px; }
.stale-dot { display: inline-block; width: 6px; height: 6px; border-radius: 50%;
             background: var(--warning); margin-right: 5px; }
#quota { font-variant-numeric: tabular-nums; }
</style>
</head>
<body>
<div class="page">

<header>
  <div class="brand">
    <h1>RepoPulse</h1>
    <span class="en">repository health</span>
  </div>
  <p class="tagline">输入一个仓库，看它是否还值得依赖。评估基于四个维度，分数 0–100。</p>
</header>

<div class="mode-panel">
  <div class="mode-tabs" role="tablist" aria-label="请求模式">
    <button class="mode-tab" role="tab" id="tab-anon"
            aria-selected="true" aria-controls="mode-body">
      <span class="dot"></span>匿名模式
    </button>
    <button class="mode-tab" role="tab" id="tab-auth" aria-selected="false">
      <span class="dot"></span>带令牌模式
    </button>
  </div>

  <div class="mode-body" id="mode-body">
    <div id="anon-pane">
      <div class="mode-explain">
        不携带任何凭证，直接请求 GitHub 公开接口。这就是实验一的做法。
      </div>
    </div>

    <div id="auth-pane" hidden>
      <div class="token-row">
        <input type="password" id="token" placeholder="粘贴访问令牌，例如 gho_xxxxxxxx"
               autocomplete="off" spellcheck="false" aria-label="访问令牌">
        <button id="toggle-token" aria-label="显示或隐藏令牌">显示</button>
      </div>
      <div class="mode-explain">
        携带 <code>Authorization: Bearer &lt;token&gt;</code> 请求头，配额从 60 次/小时提升到 5000 次/小时。
      </div>
      <div class="mode-warn">
        <svg class="ic" width="14" height="14" viewBox="0 0 24 24" fill="none"
             stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
          <path d="M12 4l9 16H3z"/><path d="M12 10v4"/><path d="M12 17h.01"/>
        </svg>
        <span>
          这是教学原型，令牌只存在于当前页面内存中，刷新即丢失，不会被保存或发送到第三方。
          但它仍会以明文出现在浏览器里——<b>正式产品绝不能这样做</b>，令牌必须由服务端代理持有。
        </span>
      </div>
    </div>

    <div class="quotabar" id="quotabar"></div>
  </div>
</div>

<div class="search-row">
  <div class="search-wrap">
    <svg class="ic" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>
    <input type="text" id="q" placeholder="owner/repo，例如 public-apis/public-apis"
           autocomplete="off" spellcheck="false" aria-label="仓库全名">
  </div>
  <button id="go">评估</button>
</div>
<div class="presets" id="presets"></div>

<div id="out"></div>

<footer>
  <div id="src"><span class="live-dot"></span>正在连接 GitHub 公开接口</div>
  <div id="quota" style="margin-top:4px"></div>
  <div style="margin-top:4px">
    原型数据源：GitHub REST API v3 —
    <code>GET /repos/{owner}/{repo}</code>、
    <code>GET /repos/{owner}/{repo}/stats/participation</code>、
    <code>GET /search/issues</code>
  </div>
  <div style="margin-top:4px">
    评分规则：活跃度 35%、维护响应 30%、社区热度 20%、新鲜度 15%；权重为配置项。
    令牌不出现在本页面，正式版本由服务端代理注入。
  </div>
</footer>

</div>

<script>
const DEMO = __DEMO__;
const FETCHED_AT = "__FETCHED__";
const ICON = { ok:'ti-circle-check', warn:'ti-alert-triangle', bad:'ti-alert-circle' };

const W = { activity: 0.35, maintenance: 0.30, community: 0.20, freshness: 0.15 };

function clamp(x, lo, hi) { return Math.max(lo, Math.min(hi, x)); }

function normActivity(commits4w) {
  if (commits4w === null || commits4w === undefined) return null;
  // 上限取 5000 次/4 周，使得顶级仓库（约 3000）不会与超大体量仓库（约 5000）同时饱和
  const v = Math.log10(1 + commits4w) / Math.log10(1 + 5000);
  return clamp(Math.round(v * 100), 0, 100);
}
function normMaintenance(rate) {
  if (rate === null || rate === undefined) return null;
  return clamp(Math.round(rate), 0, 100);
}
function normCommunity(stars, forks) {
  // star 与 fork 做对数压缩后按 7:3 合成，避免超大仓库直接顶到满分
  const s = Math.log10(1 + stars) / Math.log10(1 + 400000);
  const f = Math.log10(1 + forks) / Math.log10(1 + 80000);
  return clamp(Math.round(((s * 0.7) + (f * 0.3)) * 100), 0, 100);
}
function normFreshness(pushedAt, now) {
  const days = (now - new Date(pushedAt).getTime()) / 86400000;
  if (days <= 30) return 100;
  return clamp(Math.round(100 - (days - 30) * (100 / 700)), 0, 100);
}

function assess(repo, now) {
  if (repo.archived) {
    return { assessable: false, reason: 'archived', profile: null, score: null };
  }
  const dims = {
    activity: normActivity(repo.commits_4w),
    maintenance: normMaintenance(repo.closure_rate),
    community: normCommunity(repo.stars, repo.forks),
    freshness: normFreshness(repo.pushed_at, now),
  };
  const present = Object.entries(dims).filter(([, v]) => v !== null);
  if (present.length === 0) {
    return { assessable: false, reason: 'no_data', profile: null, score: null };
  }
  const totalW = present.reduce((acc, [k]) => acc + W[k], 0);
  const score = Math.round(
    present.reduce((acc, [k, v]) => acc + v * W[k], 0) / totalW
  );
  return { assessable: true, reason: null, profile: dims, score };
}

function gradeOf(score) {
  if (score >= 75) return { label: '良好', cls: '', note: '活跃维护，可以放心依赖。' };
  if (score >= 50) return { label: '平稳', cls: '', note: '正常运转，细节上可再观察。' };
  if (score >= 25) return { label: '偏弱', cls: 'warn', note: '维护力度不足，引入前请评估替代方案。' };
  return { label: '停滞', cls: 'bad', note: '长期缺少推进，不建议新项目依赖。' };
}

const DIM_LABEL = {
  activity: ['活跃度', '近 4 周提交'],
  maintenance: ['维护响应', 'issue 关闭率'],
  community: ['社区热度', 'star / fork'],
  freshness: ['新鲜度', '距最近推送'],
};

function ringSvg(score) {
  const r = 52, c = 2 * Math.PI * r;
  const pct = score / 100;
  const stroke = score >= 75 ? 'var(--success)'
               : score >= 50 ? 'var(--accent)'
               : score >= 25 ? 'var(--warning)' : 'var(--danger)';
  return `<svg width="128" height="128" viewBox="0 0 128 128" aria-hidden="true">
    <circle cx="64" cy="64" r="${r}" fill="none"
            stroke="var(--border)" stroke-width="7"/>
    <circle cx="64" cy="64" r="${r}" fill="none"
            stroke="${stroke}" stroke-width="7" stroke-linecap="round"
            stroke-dasharray="${(c * pct).toFixed(2)} ${c.toFixed(2)}"
            transform="rotate(-90 64 64)"/>
  </svg>
  <div class="ring-num">
    <span class="v">${score}</span>
    <span class="u">/ 100</span>
  </div>`;
}

function ringEmpty() {
  return `<div class="ring-empty"><span class="v">—</span><span class="u">不可评估</span></div>`;
}

function sparkSvg(weeks) {
  if (!weeks || weeks.length < 2) return '';
  const w = 600, h = 44, pad = 2;
  const max = Math.max(1, ...weeks);
  const step = w / (weeks.length - 1);
  const pts = weeks.map((v, i) =>
    [i * step, h - pad - (v / max) * (h - pad * 2)]);
  const d = pts.map(([x, y], i) => (i ? 'L' : 'M') + x.toFixed(1) + ' ' + y.toFixed(1)).join(' ');
  const area = d + ` L${w} ${h} L0 ${h} Z`;
  return `<svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true">
    <path d="${area}" fill="var(--bg-accent)" opacity="0.55"/>
    <path d="${d}" fill="none" stroke="var(--accent)" stroke-width="1.6"
          vector-effect="non-scaling-stroke"/>
  </svg>`;
}

function fmt(n) {
  if (n === null || n === undefined) return '—';
  if (n >= 1000) return (n / 1000).toFixed(n >= 10000 ? 0 : 1) + 'k';
  return String(n);
}

function render(repo, res, sourceNote) {
  const out = document.getElementById('out');
  const now = Date.now();

  if (!res.assessable) {
    const why = res.reason === 'archived'
      ? '该仓库已归档，所有者不再维护。'
      : '数据不足，无法给出评估。';
    out.innerHTML = `<div class="card">
      <div class="card-head">
        <div class="repo-name">${repo.full_name}</div>
        <span class="badge warn">不可评估</span>
      </div>
      ${repo.description ? `<div class="repo-desc">${repo.description}</div>` : ''}
      <div class="verdict">
        <div class="ring-wrap">${ringEmpty()}</div>
        <div>
          <div class="grade">—</div>
          <div class="grade-note">${why}</div>
        </div>
      </div>
      <div class="hint">这里不显示分数，因为"算不出来"和"算出来是零分"是两件事。给一个 0 分会让人以为仓库很糟，而事实是它被人为停止了维护。</div>
    </div>
    <div class="hint">${sourceNote}</div>`;
    return;
  }

  const g = gradeOf(res.score);
  const p = res.profile;

  const dimCards = Object.keys(DIM_LABEL).map(k => {
    const [name, unit] = DIM_LABEL[k];
    const v = p[k];
    if (v === null) {
      return `<div class="dim missing">
        <div class="k">${name}</div>
        <div class="val">数据不可得</div>
        <div class="sub">${unit}</div>
      </div>`;
    }
    let sub = unit;
    if (k === 'activity') sub = `${fmt(repo.commits_4w)} 次`;
    if (k === 'maintenance') sub = `${repo.closure_rate}%`;
    if (k === 'community') sub = `${fmt(repo.stars)} / ${fmt(repo.forks)}`;
    if (k === 'freshness') {
      const d = Math.max(0, Math.floor((now - new Date(repo.pushed_at)) / 86400000));
      sub = `${d} 天前`;
    }
    return `<div class="dim">
      <div class="k">${name}</div>
      <div class="val">${v}</div>
      <div class="sub">${sub}</div>
    </div>`;
  }).join('');

  const bars = Object.keys(DIM_LABEL).map(k => {
    const [name] = DIM_LABEL[k];
    const v = p[k];
    const w = v === null ? 0 : v;
    return `<div class="bar-row">
      <span class="bar-lab">${name}</span>
      <span class="bar-track"><span class="bar-fill" style="width:${w}%"></span></span>
      <span class="bar-val">${v === null ? '—' : v}</span>
    </div>`;
  }).join('');

  const missingNote = Object.values(p).some(v => v === null)
    ? `<div class="hint">有维度数据不可得（该仓库未启用 issue 功能），已按剩余权重重新归一。</div>`
    : '';

  out.innerHTML = `<div class="card">
    <div class="card-head">
      <div>
        <div class="repo-name">${repo.full_name}</div>
        ${repo.description ? `<div class="repo-desc">${repo.description}</div>` : ''}
        <div class="meta">
          ${repo.language ? `<span><svg class="ic" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 8l-4 4 4 4"/><path d="M16 8l4 4-4 4"/></svg>${repo.language}</span>` : ''}
          <span><svg class="ic" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l2.8 5.8 6.2.9-4.5 4.4 1.1 6.2L12 17.4 6.4 20.3l1.1-6.2L3 9.7l6.2-.9z"/></svg>${fmt(repo.stars)} star</span>
          <span><svg class="ic" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="7" cy="5" r="2"/><circle cx="17" cy="5" r="2"/><circle cx="12" cy="19" r="2"/><path d="M7 7v2a4 4 0 0 0 4 4h2a4 4 0 0 0 4-4V7"/><path d="M12 13v4"/></svg>${fmt(repo.forks)} fork</span>
          <span><svg class="ic" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>推送于 ${repo.pushed_at.slice(0, 10)}</span>
        </div>
      </div>
      <span class="badge ${g.cls}">${g.label}</span>
    </div>

    <div class="verdict">
      <div class="ring-wrap">
        ${ringSvg(res.score)}
      </div>
      <div>
        <div class="grade">健康分 ${res.score}</div>
        <div class="grade-note">${g.note}</div>
      </div>
    </div>

    <div class="dims">${dimCards}</div>
    <div class="bars">${bars}</div>
    ${missingNote}
  </div>
  <div class="card">
    <div class="spark-head">近 26 周提交趋势</div>
    <div class="spark">${sparkSvg(repo.weeks)}</div>
    <div class="hint">${sourceNote}</div>
  </div>`;
}

function toRepo(fromApi) {
  const issues = fromApi.issue_open;
  const closed = fromApi.issue_closed;
  let rate = null;
  if (issues !== null && closed !== null && (issues + closed) > 0) {
    rate = Math.round((closed / (issues + closed)) * 1000) / 10;
  }
  return {
    id: fromApi.id,
    full_name: fromApi.full_name,
    description: fromApi.description,
    language: fromApi.language,
    stars: fromApi.stargazers_count,
    forks: fromApi.forks_count,
    open_issues_count: fromApi.open_issues_count,
    archived: fromApi.archived,
    has_issues: fromApi.has_issues,
    pushed_at: fromApi.pushed_at,
    commits_year: null,
    commits_4w: fromApi.commits_4w,
    closure_rate: rate,
    issue_open: issues,
    issue_closed: closed,
    weeks: fromApi.weeks || [],
  };
}

// ---- 请求模式：'anon' 匿名 / 'auth' 携带令牌 ----
const Mode = {
  current: 'anon',
  token: '',
  get headers() {
    const h = { Accept: 'application/vnd.github+json' };
    if (this.current === 'auth' && this.token) h.Authorization = 'Bearer ' + this.token;
    return h;
  },
  get label() { return this.current === 'auth' ? '带令牌' : '匿名'; },
};

// 把响应头里的配额信息抽出来（GitHub 允许 JS 读 X-RateLimit-*）
// 入参是一个 Headers 对象（不是 Response），调用方不要把类型搞混
function quotaFromHeaders(headers) {
  if (!headers || typeof headers.get !== 'function') return null;
  const num = (k) => {
    const v = headers.get(k);
    return v === null ? null : Number(v);
  };
  const limit = num('x-ratelimit-limit');
  if (limit === null) return null;
  return {
    core: {
      limit: limit,
      remaining: num('x-ratelimit-remaining'),
      used: num('x-ratelimit-used'),
      reset: num('x-ratelimit-reset'),
      resource: headers.get('x-ratelimit-resource') || 'core',
    },
  };
}

class QuotaError extends Error {
  constructor(msg, reset) { super(msg); this.name = 'QuotaError'; this.reset = reset; }
}

function fmtClock(epoch) {
  if (!epoch) return '';
  const d = new Date(epoch * 1000);
  const p = n => String(n).padStart(2, '0');
  return p(d.getHours()) + ':' + p(d.getMinutes());
}

// /rate_limit 不计入配额，可以放心探测。
// 注意一个坑：令牌无效时这个端点会直接返回 401 且不带 X-RateLimit-* 头，
// 此时不能就此返回 null（页面会整块空白），而要回退成匿名探测并记录令牌状态。
async function probeQuota() {
  const readQuota = async (headers) => {
    const r = await fetch('https://api.github.com/rate_limit', { headers });
    if (!r.ok) return { ok: false, status: r.status };
    const d = await r.json();
    const core = (d.resources && d.resources.core) || d.rate || null;
    if (!core) return { ok: false, status: 0 };
    return { ok: true, core, search: (d.resources && d.resources.search) || null };
  };

  const anon = { Accept: 'application/vnd.github+json' };

  try {
    if (Mode.current === 'auth' && Mode.token) {
      const mine = await readQuota(Mode.headers);
      if (mine.ok && mine.core.limit > 60) {
        return { core: mine.core, search: mine.search, tokenState: 'valid' };
      }
      // 令牌被拒 → 回退匿名额度，但仍然告诉用户令牌有问题
      const fb = await readQuota(anon);
      return {
        core: fb.ok ? fb.core : null,
        search: fb.ok ? fb.search : null,
        tokenState: 'invalid',
      };
    }
    const r = await readQuota(anon);
    if (!r.ok) return null;
    return { core: r.core, search: r.search, tokenState: Mode.current === 'auth' ? 'missing' : null };
  } catch (e) {
    return null;
  }
}

function quotaText(q) {
  if (!q || !q.core) return '';
  const s = q.search ? `　搜索 ${q.search.remaining} / ${q.search.limit}` : '';
  return `${Mode.label}配额 ${q.core.remaining} / ${q.core.limit}${s}` +
         `，${fmtClock(q.core.reset)} 重置`;
}

function renderQuota(q, stale) {
  const el = document.getElementById('quotabar');
  if (!el) return;

  if (q && q.tokenState === 'invalid' && (!q || !q.core)) {
    el.innerHTML = '<span class="tag" style="color:var(--danger);border-color:var(--danger)">令牌无效</span>'
      + '<span style="color:var(--danger)">GitHub 返回 401 Bad credentials，'
      + '请检查令牌是否完整或已过期</span>';
    return;
  }
  if (!q || !q.core) { el.innerHTML = ''; return; }

  const dot = stale ? 'stale-dot' : 'live-dot';
  const limit = q.core.limit;
  const tag = q.tokenState === 'valid' ? '已认证'
            : q.tokenState === 'invalid' ? '令牌无效'
            : q.tokenState === 'missing' ? '未填令牌'
            : '匿名';
  const invalid = q.tokenState === 'invalid'
    ? `<span class="tag" style="color:var(--danger);border-color:var(--danger)">Bad credentials</span>`
    : '';

  const search = q.search
    ? `　·　搜索 <b>${q.search.remaining}</b> / ${q.search.limit} 每分钟`
    : '';

  el.innerHTML = `
    <span><span class="${dot}"></span>${Mode.label}模式</span>
    <span>核心配额 <b>${q.core.remaining}</b> / ${limit} 每小时${search}</span>
    <span class="tag">${tag}</span>
    ${invalid}
    <span style="margin-left:auto;color:var(--text-muted)">
      重置于 ${fmtClock(q.core.reset)}
    </span>`;

  if (q.tokenState === 'invalid') {
    el.innerHTML += '<div style="flex-basis:100%;margin-top:8px;color:var(--danger);font-size:12.5px;line-height:1.6">'
      + '令牌无效，GitHub 返回 <code>Bad credentials</code>，当前实际按匿名配额计算。'
      + '请检查令牌是否完整、是否已过期。</div>';
  }
}

const QUOTA_NOTE = '匿名调用按出口 IP 计 60 次/小时，用尽后 GitHub 一律返回 403（不是权限问题）';

async function liveFetch(full) {
  const [owner, name] = full.split('/');
  if (!owner || !name) throw new Error('格式应为 owner/repo');

  let lastHeaders = null;
  const j = async (url) => {
    const r = await fetch(url, { headers: Mode.headers });
    lastHeaders = r.headers;
    if (r.status === 404) throw new Error('仓库不存在');
    if (r.status === 403 || r.status === 429) {
      const reset = Number(r.headers.get('x-ratelimit-reset')) || null;
      const left = r.headers.get('x-ratelimit-remaining');
      let why = '';
      try { const b = await r.json(); why = (b && b.message) || ''; } catch (e) {}
      // 403 有两种：配额耗尽，以及真正的行政拒绝。只有前者才说是限流
      if (left === '0' || /rate limit/i.test(why)) {
        throw new QuotaError(
          `匿名配额已用尽（每 IP 每小时 60 次），${fmtClock(reset)} 重置后再试`, reset);
      }
      throw new Error('403 Forbidden' + (why ? '：' + why.replace(/\\.\\s*$/, '') : ''));
    }
    if (!r.ok) throw new Error('接口返回 ' + r.status);
    return r.json();
  };

  const base = await j(`https://api.github.com/repos/${owner}/${name}`);
  let weeks = [], commits4w = null;
  try {
    const part = await j(`https://api.github.com/repos/${owner}/${name}/stats/participation`);
    weeks = (part.all || []).slice(-26);
    commits4w = (part.all || []).slice(-4).reduce((a, b) => a + b, 0);
  } catch (e) { /* 提交统计可能预热中，忽略 */ }

  let issue_open = null, issue_closed = null;
  if (base.has_issues) {
    try {
      const q = encodeURIComponent(`repo:${owner}/${name} type:issue state:open`);
      const o = await j(`https://api.github.com/search/issues?q=${q}&per_page=1`);
      issue_open = o.total_count;
      const q2 = encodeURIComponent(`repo:${owner}/${name} type:issue state:closed`);
      const c = await j(`https://api.github.com/search/issues?q=${q2}&per_page=1`);
      issue_closed = c.total_count;
    } catch (e) { /* 搜索配额可能受限，留空 */ }
  }

  let quota = null;
  try { quota = quotaFromHeaders(lastHeaders); } catch (e) { quota = null; }

  return { ...base, commits_4w: commits4w, issue_open, issue_closed, weeks,
           _quota: quota };
}

function findDemo(full) {
  const key = full.trim().toLowerCase();
  return DEMO.find(r => r.full_name.toLowerCase() === key);
}

async function evaluate(full) {
  const out = document.getElementById('out');
  const src = document.getElementById('src');
  if (!full || !full.includes('/')) {
    out.innerHTML = `<div class="err">请输入 owner/repo 形式，例如 public-apis/public-apis</div>`;
    return;
  }
  out.innerHTML = `<div class="card">
    <div class="skeleton" style="width:38%"></div>
    <div class="skeleton" style="width:64%"></div>
    <div class="skeleton" style="width:52%"></div>
  </div>`;

  const quota = await probeQuota();
  renderQuota(quota, false);

  try {
    // 只有确认"当前这个模式"确实没额度时才拦。
    // 令牌无效时 probeQuota 会回退成匿名额度并标记 invalid，这种情况不应拦截，
    // 而应让请求照常发出，由上游返回 401 再据实告知。
    const usable = quota && quota.core && quota.tokenState !== 'invalid';
    if (usable && quota.core.remaining <= 0) {
      const who = Mode.current === 'auth' ? '带令牌' : '匿名';
      throw new QuotaError(
        `${who}配额已用尽（${quota.core.limit} 次/小时），${fmtClock(quota.core.reset)} 重置后再试`,
        quota.core.reset);
    }
    const t0 = performance.now();
    const raw = await liveFetch(full);
    const ms = Math.round(performance.now() - t0);
    const badge = Mode.current === 'auth'
      ? `<span class="live-dot"></span><b>实时数据</b>（带令牌，${ms} ms，配额 ${raw._quota ? raw._quota.core.remaining + ' / ' + raw._quota.core.limit : '—'}）`
      : `<span class="live-dot"></span><b>实时数据</b>（匿名，${ms} ms）`;
    render(toRepo(raw), assess(toRepo(raw), Date.now()), badge);
    src.innerHTML = '<span class="live-dot"></span>已连接 GitHub 公开接口';
  } catch (e) {
    const demo = findDemo(full);
    const isQuota = e instanceof QuotaError || e.name === 'QuotaError';
    const resetAt = (e && e.reset) || (quota && quota.core && quota.core.reset) || null;
    renderQuota(quota, true);
    if (demo) {
      let detail;
      if (isQuota) {
        detail = `接口配额已用尽（${Mode.label}模式${resetAt ? '，' + fmtClock(resetAt) + ' 重置' : ''}）。
                  下面是快照数据，抓取于 ${FETCHED_AT}，本身仍然有效。`;
      } else if (/仓库不存在/.test(e.message)) {
        detail = `线上接口查不到这个仓库（可能已改名或转为私有）。
                  下面是快照数据，抓取于 ${FETCHED_AT}。`;
      } else {
        detail = `线上接口调用失败（${e.name}: ${e.message}）。下面是快照数据，抓取于 ${FETCHED_AT}。`;
      }
      render(demo, assess(demo, Date.now()),
             `<span class="stale-dot"></span>离线快照 — ${detail.replace(/\\s+/g, ' ').trim()}`);
      src.innerHTML = '<span class="stale-dot"></span>使用内嵌快照';
    } else {
      const extra = isQuota ? `<div class="hint">${QUOTA_NOTE}</div>` : '';
      out.innerHTML = `<div class="err">${e.message}${isQuota ? '' : '<br>可试用下面的示例仓库。'}</div>${extra}`;
    }
  }
}

function setMode(mode) {
  Mode.current = mode;
  document.getElementById('tab-anon').setAttribute('aria-selected', String(mode === 'anon'));
  document.getElementById('tab-auth').setAttribute('aria-selected', String(mode === 'auth'));
  document.getElementById('anon-pane').hidden = mode !== 'anon';
  document.getElementById('auth-pane').hidden = mode !== 'auth';
  if (mode === 'auth') {
    document.getElementById('token').focus();
  }
  evaluate(document.getElementById('q').value.trim());
}

function init() {
  const presets = document.getElementById('presets');
  DEMO.forEach(r => {
    const b = document.createElement('button');
    b.className = 'chip';
    b.textContent = r.full_name;
    b.onclick = () => {
      document.getElementById('q').value = r.full_name;
      evaluate(r.full_name);
    };
    presets.appendChild(b);
  });

  document.getElementById('go').onclick = () => {
    evaluate(document.getElementById('q').value.trim());
  };
  document.getElementById('q').addEventListener('keydown', e => {
    if (e.key === 'Enter') evaluate(e.target.value.trim());
  });

  document.getElementById('tab-anon').onclick = () => setMode('anon');
  document.getElementById('tab-auth').onclick = () => setMode('auth');

  const tokenInput = document.getElementById('token');
  tokenInput.addEventListener('keydown', e => {
    if (e.key === 'Enter') {
      Mode.token = tokenInput.value.trim();
      evaluate(document.getElementById('q').value.trim());
    }
  });
  tokenInput.addEventListener('input', () => { Mode.token = tokenInput.value.trim(); });

  const toggle = document.getElementById('toggle-token');
  toggle.onclick = () => {
    const isPwd = tokenInput.type === 'password';
    tokenInput.type = isPwd ? 'text' : 'password';
    toggle.textContent = isPwd ? '隐藏' : '显示';
  };

  const params = new URLSearchParams(location.search);
  const first = params.get('repo') || 'public-apis/public-apis';
  document.getElementById('q').value = first;
  evaluate(first);
}

init();
</script>
</body>
</html>
"""

HTML = HTML.replace("__DEMO__", DEMO_JSON).replace("__FETCHED__", FETCHED)
OUT.mkdir(parents=True, exist_ok=True)
target = OUT / "RepoPulse原型.html"
target.write_text(HTML, encoding="utf-8")
print(f"  {target.name}  {target.stat().st_size // 1024} KB")
