#!/usr/bin/env python3
"""绘制作业三所需的架构图与时序图。

视觉规范（依 AGENTS.md）：纯平面、无渐变/阴影/模糊、最多两套色、横排节点不超过 4 个、
图标用 Tabler 描边字形、不用 emoji、标签统一 sentence case、字号不小于 11px。
输出为报告插图，故外层背景保持白色（文档为白纸印刷，不适用深色模式）。
"""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "shots"
SHOTS.mkdir(parents=True, exist_ok=True)
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

FONT_LINK = ('<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/'
             '@tabler/icons-webfont@3.19.0/dist/tabler-icons.min.css">')

CSS = """
* { margin:0; padding:0; box-sizing:border-box; }
body { background:#fff; font-family:"PingFang SC","Helvetica Neue",sans-serif;
       color:#1d2129; padding:26px 30px; }
.canvas { border:1px solid #e3e6ea; border-radius:10px; padding:26px 28px; background:#fff; }
.tier { display:flex; justify-content:center; gap:14px; }
.node { border:1px solid #c8ced8; border-radius:8px; padding:16px 20px;
        width:330px; flex:0 0 auto; text-align:center; background:#fff; }
.node .icon { font-size:27px; color:#5b6472; display:block; margin-bottom:10px; line-height:1; }
.node .name { font-size:20px; font-weight:500; line-height:1.35; }
.node .desc { font-size:15px; color:#6b7480; margin-top:5px; line-height:1.45; }
.node.hi { border-color:#8fb3d9; background:#f2f7fc; }
.node.hi .icon { color:#2f6fa8; }
.arrow { text-align:center; color:#98a1b0; font-size:26px; line-height:1; margin:12px 0; }
.arrow .label { font-size:15px; color:#6b7480; margin-top:6px; display:block; }
.legend { margin-top:18px; font-size:15px; color:#6b7480; display:flex; gap:22px; justify-content:center; }
.chip { display:inline-block; padding:3px 10px; border-radius:4px; font-size:14px; }
.c1 { background:#f2f7fc; border:1px solid #8fb3d9; color:#2f6fa8; }
.c2 { background:#f6f2fa; border:1px solid #b9a5d0; color:#6b4d8f; }
.t { width:100%; border-collapse:collapse; font-size:17px; }
.t th { text-align:left; font-weight:500; color:#5b6472; padding:11px 13px;
        border-bottom:1px solid #e3e6ea; background:#f7f8fa; }
.t td { padding:11px 13px; border-bottom:1px solid #eef0f3; vertical-align:top; }
.t tr:last-child td { border-bottom:none; }
.mono { font-family:Menlo,monospace; font-size:15px; }
h3 { font-size:20px; font-weight:500; margin:0 0 15px 0; }
h3 .sub { font-size:15px; color:#6b7480; font-weight:400; margin-left:10px; }
"""


def render(name, body, width=820, extra=""):
    from PIL import Image
    html = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
{FONT_LINK}<style>{CSS}{extra}</style></head><body>{body}</body></html>"""
    tmp = SHOTS / f"_{name}.html"
    tmp.write_text(html, encoding="utf-8")
    raw = SHOTS / f"_{name}_raw.png"
    subprocess.run([
        CHROME, "--headless", "--disable-gpu", "--hide-scrollbars",
        "--force-device-scale-factor=2", f"--screenshot={raw}",
        f"--window-size={width},1500", "--virtual-time-budget=6000",
        f"file://{tmp}",
    ], capture_output=True)
    tmp.unlink(missing_ok=True)
    img = Image.open(raw).convert("RGB")
    w, h = img.size
    px = img.load()
    bottom = h - 1
    while bottom > 0:
        if any(px[x, bottom] != (255, 255, 255) for x in range(0, w, 3)):
            break
        bottom -= 1
    img = img.crop((0, 0, w, min(h, bottom + 26)))
    img.save(raw, "PNG")
    raw.replace(SHOTS / f"{name}.png")
    p = SHOTS / f"{name}.png"
    print(f"  {name}.png  {w // 2}x{img.size[1] // 2}  {p.stat().st_size // 1024}KB")
    return p


def node(icon, name, desc, hi=False):
    cls = "node hi" if hi else "node"
    return f'<div class="{cls}"><i class="ti {icon} icon" aria-hidden="true"></i>' \
           f'<div class="name">{name}</div><div class="desc">{desc}</div></div>'


def s_architecture():
    body = f"""
<h3>三层结构<span class="sub">凭证只存在于中间层，浏览器永远拿不到</span></h3>
<div class="tier">
  {node("ti-browser", "浏览器", "渲染页面，不含凭证")}
</div>
<div class="arrow"><i class="ti ti-arrow-down" aria-hidden="true"></i>
  <span class="label">fetch /api/repos/:id　HTTPS</span></div>
<div class="tier">
  {node("ti-server", "RepoPulse 代理服务", "取数、归一、合成健康分", hi=True)}
</div>
<div class="arrow"><i class="ti ti-arrow-down" aria-hidden="true"></i>
  <span class="label">Authorization: Bearer 已注入</span></div>
<div class="tier">
  {node("ti-database", "GitHub REST API", "四个端点，配额 5000/小时")}
</div>
<div class="legend">
  <span><span class="chip c1">业务层</span></span>
  <span>凭证边界位于代理服务内部</span>
</div>
"""
    return render("a3_architecture", f'<div class="canvas">{body}</div>', width=660)


def s_endpoints():
    rows = [
        ("GET /repos/{owner}/{repo}", "仓库基础信息", "star、fork、archived、pushed_at", "core"),
        ("GET /repos/{owner}/{repo}/stats/participation", "52 周提交数", "活跃度原始指标", "core"),
        ("GET /search/issues", "issue 计数", "维护响应（open 与 closed 各一次）", "search"),
        ("GET /repos/{owner}/{repo}/commits", "兜底提交查询", "participation 返回 202 时回退", "core"),
    ]
    trs = "".join(
        f'<tr><td class="mono">{ep}</td><td>{use}</td><td>{field}</td>'
        f'<td><span class="chip {"c1" if bucket == "core" else "c2"}">{bucket}</span></td></tr>'
        for ep, use, field, bucket in rows)
    body = f"""
<h3>取数端点清单<span class="sub">一个快照需要 4 次请求，其中 2 次走搜索接口</span></h3>
<table class="t">
<tr><th style="width:42%">端点</th><th style="width:18%">用途</th><th style="width:26%">取回什么</th><th>配额类别</th></tr>
{trs}
</table>
<div class="legend">
  <span><span class="chip c1">core</span> 5000 次/小时</span>
  <span><span class="chip c2">search</span> 30 次/分钟</span>
</div>
"""
    return render("a3_endpoints", f'<div class="canvas">{body}</div>', width=680)


def s_sequence():
    steps = [
        ("用户", "代理服务", "GitHub API", "说明"),
        ("输入 owner/repo", "", "", "触发一次评估"),
        ("", "GET /repos/{owner}/{repo}", "", "拿基础信息与 archived 标志"),
        ("", "判断 archived", "", "已归档则直接返回不可评估"),
        ("", "GET stats/participation", "", "取 52 周提交数"),
        ("", "GET search/issues ×2", "", "取 open 与 closed 的 total_count"),
        ("", "归一 + 加权", "", "四个维度合成健康分"),
        ("分数与画像", "", "", "返回缓存快照"),
    ]
    trs = []
    for i, (a, b, c, note) in enumerate(steps):
        tag = "th" if i == 0 else "td"
        trs.append(
            f"<tr><{tag}>{a}</{tag}><{tag} class='mono'>{b}</{tag}>"
            f"<{tag} class='mono'>{c}</{tag}><{tag} style='color:#6b7480'>{note}</{tag}></tr>")
    body = f"""
<h3>一次评估的时序<span class="sub">缓存命中时只有最后一步</span></h3>
<table class="t">
{''.join(trs)}
</table>
<div class="legend"><span>首次评估约 4 次上游请求，缓存有效期 6 小时</span></div>
"""
    return render("a3_sequence", f'<div class="canvas">{body}</div>', width=680)


def s_failure():
    rows = [
        ("archived 为 true", "409", "not_assessable / archived", "不显示分数，显示已归档说明"),
        ("仓库不存在", "404", "repo_not_found", "提示检查 owner/repo"),
        ("participation 返回 202", "—", "回退到 commits 计数", "对用户透明，仅降级数据精度"),
        ("has_issues 为 false", "—", "维度缺失", "按剩余权重重新归一"),
        ("搜索配额耗尽", "429", "upstream_rate_limited", "提示稍后重试，给出重置时间"),
        ("上游 5xx", "502", "upstream_error", "指数退避重试两次"),
    ]
    trs = "".join(
        f'<tr><td>{cond}</td><td class="mono">{code}</td>'
        f'<td class="mono">{reason}</td><td style="color:#6b7480">{action}</td></tr>'
        for cond, code, reason, action in rows)
    body = f"""
<h3>边界状态与错误码<span class="sub">不可评估与低分必须分开显示</span></h3>
<table class="t">
<tr><th style="width:26%">触发条件</th><th style="width:10%">HTTP</th>
<th style="width:28%">reason</th><th>处理方式</th></tr>
{trs}
</table>
"""
    return render("a3_errors", f'<div class="canvas">{body}</div>', width=680)


def s_scoring():
    rows = [
        ("活跃度", "35%", "stats/participation 近 4 周提交数", "log(1+x) 后按上限归一"),
        ("维护响应", "30%", "issue 关闭率 closed/(open+closed)", "线性映射到 0–100"),
        ("社区热度", "20%", "star 与 fork 的存量", "log10 后归一"),
        ("新鲜度", "15%", "当前时间减 pushed_at", "30 天内满分，逐日衰减"),
    ]
    trs = "".join(
        f'<tr><td>{dim}</td><td class="mono">{w}</td><td>{raw}</td>'
        f'<td style="color:#6b7480">{norm}</td></tr>'
        for dim, w, raw, norm in rows)
    body = f"""
<h3>四个维度与权重<span class="sub">权重是配置项，合计恒为 1</span></h3>
<table class="t">
<tr><th style="width:16%">维度</th><th style="width:10%">默认权重</th>
<th style="width:38%">原始指标</th><th>归一方式</th></tr>
{trs}
</table>
<div class="legend"><span>健康等级：良好 ≥75　平稳 50–74　偏弱 25–49　停滞 &lt;25</span></div>
"""
    return render("a3_scoring", f'<div class="canvas">{body}</div>', width=680)


def main():
    print("渲染图表：")
    s_architecture()
    s_endpoints()
    s_sequence()
    s_scoring()
    s_failure()
    print("done")


if __name__ == "__main__":
    main()
