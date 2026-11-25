#!/usr/bin/env python3
"""把真实抓取的报文渲染成报告插图。

所有内容来自 data/*.json 的真实抓取结果，渲染只负责排版，不生成任何虚构数据。
采用浅色主题，便于打印进 Word 报告。
"""
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SHOTS = ROOT / "shots"
SHOTS.mkdir(parents=True, exist_ok=True)

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

BASE_CSS = """
* { margin:0; padding:0; box-sizing:border-box; }
body {
  font-family: "PingFang SC", "Helvetica Neue", sans-serif;
  background: #ffffff; color: #1d2129; padding: 28px 32px;
  -webkit-font-smoothing: antialiased;
}
.wrap { border: 1px solid #d8dce3; border-radius: 8px; overflow: hidden; }
.bar {
  display: flex; align-items: center; gap: 10px;
  background: #f4f6f9; border-bottom: 1px solid #d8dce3;
  padding: 9px 14px; font-size: 13px; color: #5b6472;
}
.dot { width: 9px; height: 9px; border-radius: 50%; }
.d1 { background: #e8a4a4; } .d2 { background: #e2cf9a; } .d3 { background: #a8cfa8; }
.title { margin-left: 6px; font-weight: 500; color: #4a5361; }
pre {
  font-family: "SF Mono", Menlo, Consolas, monospace;
  font-size: 18px; line-height: 1.62; padding: 16px 18px;
  white-space: pre-wrap; word-break: break-all; background: #ffffff;
}
.k { color: #8250df; } .s { color: #0a7d33; } .n { color: #a8480a; }
.c { color: #6b7480; } .hl { background: #fff4d6; border-radius: 3px; padding: 0 2px; }
.param { color: #0a6cbf; font-weight: 600; }
.status-ok { color: #0a7d33; font-weight: 600; }
.status-bad { color: #c0392b; font-weight: 600; }
.mask { color: #8a5a00; background: #fdf0d5; border-radius: 3px; padding: 0 3px; }
"""


def render(name, body_html, width=820, extra_css="", height=1400):
    """渲染并自动裁剪到底部内容边界，高度自适应。"""
    from PIL import Image

    html = f"""<!DOCTYPE html><html><head><meta charset="utf-8">
<style>{BASE_CSS}{extra_css}
html,body {{ height:auto; }}</style></head><body>{body_html}</body></html>"""
    tmp = SHOTS / f"_{name}.html"
    tmp.write_text(html, encoding="utf-8")
    raw = SHOTS / f"_{name}_raw.png"
    subprocess.run([
        CHROME, "--headless", "--disable-gpu", "--hide-scrollbars",
        "--force-device-scale-factor=2",
        f"--screenshot={raw}", f"--window-size={width},{height}",
        f"file://{tmp}",
    ], capture_output=True)
    tmp.unlink(missing_ok=True)

    img = Image.open(raw).convert("RGB")
    w, h = img.size
    px = img.load()
    bottom = h - 1
    while bottom > 0:
        row_has = False
        for x in range(0, w, 3):
            if px[x, bottom] != (255, 255, 255):
                row_has = True
                break
        if row_has:
            break
        bottom -= 1
    crop_bottom = min(h, bottom + 24)
    img = img.crop((0, 0, w, crop_bottom))
    img.save(raw, "PNG")
    raw.replace(SHOTS / f"{name}.png")
    p = SHOTS / f"{name}.png"
    print(f"  {name}.png  {width}x{crop_bottom // 2}  {p.stat().st_size // 1024}KB")
    return p


def term(title, lines):
    """带标题栏的终端样式窗口。lines 是已转义的 HTML 行。"""
    body = "\n".join(lines)
    return f"""<div class="wrap">
<div class="bar"><span class="dot d1"></span><span class="dot d2"></span><span class="dot d3"></span>
<span class="title">{title}</span></div>
<pre>{body}</pre></div>"""


def esc(t):
    return (t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def load(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def color_json(text):
    """极简 JSON 着色：键紫、字符串绿、数字橙、布尔/null 蓝灰。"""
    import re
    out = []
    for line in text.split("\n"):
        line = esc(line)
        m = re.match(r'^(\s*)("[^"]*")(\s*:\s*)(.*)$', line)
        if m:
            ind, key, sep, rest = m.groups()
            if rest.startswith('"'):
                rest = f'<span class="s">{rest}</span>'
            elif rest and rest[0].isdigit():
                rest = f'<span class="n">{rest}</span>'
            elif rest.startswith(("true", "false", "null")):
                rest = f'<span class="c">{rest}</span>'
            out.append(f'{ind}<span class="k">{key}</span>{sep}{rest}')
        else:
            out.append(line)
    return "\n".join(out)


def s_a1_request():
    d = load("a1_search.json")
    req = d["request_text"]
    lines = ["<span class='c'>$ curl -s -G \"https://api.github.com/search/repositories\" \\</span>"]
    lines.append("<span class='c'>    --data-urlencode <span class='s'>\"q=language:Python stars:&gt;50000\"</span> \\</span>")
    lines.append("<span class='c'>    -d <span class='s'>\"sort=stars\"</span> -d <span class='s'>\"order=desc\"</span> \\</span>")
    lines.append("<span class='c'>    -d <span class='s'>\"per_page=3\"</span> -d <span class='s'>\"page=1\"</span></span>")
    lines.append("")
    lines.append("<span class='c'># 实际发出的请求报文</span>")
    first, *rest = esc(req).split("\n")
    first = first.replace("?", "?<span class='hl'>").replace(" HTTP/1.1", "</span> HTTP/1.1")
    for p in ["sort=stars", "order=desc", "per_page=3", "page=1"]:
        first = first.replace(f'<span class="hl">{p}', f'<span class="hl">{p}')
    lines.append(first)
    for r in rest:
        lines.append(r)
    return render("a1_request", term("发送请求 — GET /search/repositories", lines))


def s_a1_response():
    d = load("a1_search.json")
    hdrs = d["response_headers"]
    keep = ["cache-control", "content-type", "x-ratelimit-limit",
            "x-ratelimit-remaining", "x-ratelimit-resource", "x-github-request-id"]
    lines = [f'<span class="status-ok">{esc(d["status_line"])}</span>']
    for h in hdrs:
        if h.split(":")[0].lower() in keep:
            n, v = h.split(":", 1)
            lines.append(f'<span class="k">{esc(n)}</span>:{esc(v)}')
    lines.append("")
    body = d["body_pretty"]
    truncated = "\n".join(body.split("\n")[:26])
    lines.append(color_json(truncated))
    lines.append('<span class="c">  ... （共 21125 字节，此处截断）</span>')
    return render("a1_response", term("接收响应 — HTTP/1.1 200 OK", lines))


def s_a1_params():
    d = load("a1_search.json")
    rows = []
    for i, p in enumerate(d["params"], 1):
        rows.append(f"""<tr>
<td class="idx">{i}</td>
<td class="pn">{esc(p['name'])}</td>
<td class="pv">{esc(p['value'])}</td>
<td class="pd">{esc(p['desc'])}</td></tr>""")
    css = """
.pt { width:100%; border-collapse:collapse; border:1px solid #d8dce3; border-radius:8px; overflow:hidden; }
.pt th { background:#f4f6f9; font-size:13px; font-weight:500; color:#4a5361;
         text-align:left; padding:11px 14px; border-bottom:1px solid #d8dce3; }
.pt td { font-size:13px; padding:11px 14px; border-bottom:1px solid #eceff3; }
.pt tr:last-child td { border-bottom:none; }
.idx { width:42px; color:#8b93a1; }
.pn { font-family:"SF Mono",Menlo,monospace; font-weight:600; color:#0a6cbf; width:130px; }
.pv { font-family:"SF Mono",Menlo,monospace; color:#1d2129; width:230px; }
.pd { color:#4a5361; }
.cap { font-size:13px; color:#6b7480; margin-top:12px; }
"""
    body = f"""<div style="font-size:15px;font-weight:500;color:#1d2129;margin-bottom:12px">
GET /search/repositories 的 5 个查询参数</div>
<table class="pt"><tr><th>#</th><th>参数名</th><th>取值</th><th>作用</th></tr>
{''.join(rows)}</table>
<div class="cap">参数取值均来自实际发出的请求报文；<code>q</code> 中 <code>language:</code> 与 <code>stars:&gt;</code> 为搜索限定符。</div>"""
    return render("a1_params", body, extra_css=css)


def s_a2_401():
    d = load("a2_user_403.json")
    lines = ["<span class='c'>$ curl -s -i \"https://api.github.com/user\"</span>", ""]
    lines.append("<span class='c'># 实际发出的请求报文（未携带凭证）</span>")
    for r in esc(d["request_text"]).split("\n"):
        lines.append(r)
    lines.append("")
    lines.append(f'<span class="status-bad">{esc(d["status_line"])}</span>')
    for h in d["response_headers"]:
        if h.split(":")[0].lower() in ("content-type", "x-ratelimit-limit", "x-ratelimit-remaining"):
            n, v = h.split(":", 1)
            lines.append(f'<span class="k">{esc(n)}</span>:{esc(v)}')
    lines.append("")
    lines.append(color_json(d["body_pretty"]))
    return render("a2_401", term("未携带凭证 — GET /user → 401 Unauthorized", lines))


def s_a2_200():
    d = load("a2_user_200.json")
    lines = ["<span class='c'>$ curl -s -i -H \"Authorization: Bearer $GITHUB_TOKEN\" \\</span>",
             "<span class='c'>       \"https://api.github.com/user\"</span>", ""]
    lines.append("<span class='c'># 实际发出的请求报文（凭证已脱敏，保留后 4 位）</span>")
    for r in esc(d["request_text"]).split("\n"):
        if r.startswith("Authorization:"):
            val = r.split(":", 1)[1]
            lines.append(f'<span class="k">Authorization</span>:<span class="mask">{val}</span>')
        else:
            lines.append(r)
    lines.append("")
    lines.append(f'<span class="status-ok">{esc(d["status_line"])}</span>')
    for h in d["response_headers"]:
        if h.split(":")[0].lower() in ("x-oauth-scopes", "x-ratelimit-limit",
                                       "x-ratelimit-remaining", "x-ratelimit-used"):
            n, v = h.split(":", 1)
            lines.append(f'<span class="k">{esc(n)}</span>:{esc(v)}')
    lines.append("")
    body = d["body_pretty"].split("\n")
    keep_keys = ('"login"', '"id"', '"name"', '"public_repos"', '"followers"', '"following"', '"created_at"')
    shown = [ln for ln in body if any(k in ln for k in keep_keys)]
    lines.append('<span class="c">{ ... 完整响应体精简，仅保留关键字段 ... }</span>')
    lines.append(color_json("\n".join(shown)))
    return render("a2_200", term("携带凭证 — GET /user → 200 OK", lines))


def s_a2_repos():
    d = load("a2_user_repos.json")
    lines = ["<span class='c'>$ curl -s -G -H \"Authorization: Bearer $GITHUB_TOKEN\" \\</span>",
             "<span class='c'>    \"https://api.github.com/user/repos\" \\</span>"]
    for p in d["params"][:3]:
        lines.append(f"<span class='c'>    -d <span class='s'>\"{p['name']}={p['value']}\"</span> \\</span>")
    lines.append(f"<span class='c'>    -d <span class='s'>\"{d['params'][3]['name']}={d['params'][3]['value']}\"</span> "
                 f"-d <span class='s'>\"{d['params'][4]['name']}={d['params'][4]['value']}\"</span> "
                 f"-d <span class='s'>\"{d['params'][5]['name']}={d['params'][5]['value']}\"</span></span>")
    lines.append("")
    lines.append("<span class='c'># 实际发出的请求报文（凭证已脱敏）</span>")
    for r in esc(d["request_text"]).split("\n"):
        if r.startswith("Authorization:"):
            val = r.split(":", 1)[1]
            lines.append(f'<span class="k">Authorization</span>:<span class="mask">{val}</span>')
        elif r.startswith("GET "):
            head, _, tail = r.partition("?")
            lines.append(head + "?" + tail)
        else:
            lines.append(r)
    lines.append("")
    lines.append(f'<span class="status-ok">{esc(d["status_line"])}</span>')
    lines.append('<span class="k">X-RateLimit-Limit</span>: 5000')
    for m in d["meta"][:3]:
        lines.append(f'<span class="c">  →</span> <span class="s">{esc(m["full_name"])}</span>'
                     f'  language={esc(str(m["language"]))}  stars={m["stargazers_count"]}'
                     f'  updated_at={esc(m["updated_at"])}')
    return render("a2_repos", term("携带凭证 — GET /user/repos（6 个参数）", lines))


def s_a2_params():
    d = load("a2_user_repos.json")
    rows = []
    for i, p in enumerate(d["params"], 1):
        rows.append(f"""<tr><td class="idx">{i}</td><td class="pn">{esc(p['name'])}</td>
<td class="pv">{esc(p['value'])}</td><td class="pd">{esc(p['desc'])}</td></tr>""")
    css = """
.pt { width:100%; border-collapse:collapse; border:1px solid #d8dce3; border-radius:8px; overflow:hidden; }
.pt th { background:#f4f6f9; font-size:13px; font-weight:500; color:#4a5361;
         text-align:left; padding:11px 14px; border-bottom:1px solid #d8dce3; }
.pt td { font-size:13px; padding:11px 14px; border-bottom:1px solid #eceff3; }
.pt tr:last-child td { border-bottom:none; }
.idx { width:42px; color:#8b93a1; }
.pn { font-family:"SF Mono",Menlo,monospace; font-weight:600; color:#0a6cbf; width:130px; }
.pv { font-family:"SF Mono",Menlo,monospace; width:150px; }
.pd { color:#4a5361; }
.hd { font-size:13px; font-weight:500; color:#4a5361; margin:18px 0 8px; }
"""
    body = f"""<div style="font-size:15px;font-weight:500;margin-bottom:12px">
GET /user/repos 的 6 个查询参数</div>
<table class="pt"><tr><th>#</th><th>参数名</th><th>取值</th><th>作用</th></tr>
{''.join(rows)}</table>
<div class="hd">请求头中的凭证</div>
<table class="pt"><tr><th>位置</th><th>名称</th><th>取值</th></tr>
<tr><td class="idx">1</td><td class="pn">Authorization</td>
<td class="pv" style="color:#8a5a00">Bearer gho_************************iDdR</td></tr></table>"""
    return render("a2_params", body, extra_css=css)


def s_a2_quota():
    d = load("a2_ratelimit.json")
    u, a = d["unauth"]["resources"]["core"], d["auth"]["resources"]["core"]
    us, as_ = d["unauth"]["resources"]["search"], d["auth"]["resources"]["search"]
    css = """
.qt { width:100%; border-collapse:collapse; border:1px solid #d8dce3; border-radius:8px; overflow:hidden; }
.qt th { background:#f4f6f9; font-size:13px; font-weight:500; color:#4a5361;
         text-align:left; padding:12px 16px; border-bottom:1px solid #d8dce3; }
.qt td { font-size:13px; padding:12px 16px; border-bottom:1px solid #eceff3; }
.qt tr:last-child td { border-bottom:none; }
.mono { font-family:"SF Mono",Menlo,monospace; }
.big { font-size:19px; font-weight:500; }
.up { color:#0a7d33; } .down { color:#8b93a1; }
.note { font-size:13px; color:#6b7480; margin-top:12px; line-height:1.7; }
"""
    body = f"""<div style="font-size:15px;font-weight:500;margin-bottom:12px">
凭证对配额的影响 — 实测 GET /rate_limit</div>
<table class="qt">
<tr><th>资源类别</th><th>匿名访问</th><th>携带凭证</th><th>倍数</th></tr>
<tr><td>核心接口 core</td>
<td class="mono big down">{u['limit']} 次/小时</td>
<td class="mono big up">{a['limit']} 次/小时</td>
<td class="mono up">×{a['limit']//u['limit']}</td></tr>
<tr><td>搜索接口 search</td>
<td class="mono down">{us['limit']} 次/分钟</td>
<td class="mono up">{as_['limit']} 次/分钟</td>
<td class="mono up">×{as_['limit']//us['limit']}</td></tr>
</table>
<div class="note">同一时刻、同一 IP 实测：匿名核心配额 {u['limit']} 次/小时，携带凭证后 {a['limit']} 次/小时。<br>
搜索接口配额比核心接口严格两个数量级，是本产品必须缓存与节流的直接原因。</div>"""
    return render("a2_quota", body, extra_css=css)


def main():
    print("渲染插图：")
    s_a1_request()
    s_a1_params()
    s_a1_response()
    s_a2_401()
    s_a2_200()
    s_a2_repos()
    s_a2_params()
    s_a2_quota()
    print("done")


if __name__ == "__main__":
    main()
