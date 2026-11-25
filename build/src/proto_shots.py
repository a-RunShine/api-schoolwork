#!/usr/bin/env python3
"""把原型页面渲染成报告插图（build/shots/a3_proto_*.png）。

需要页面能取到实时数据；匿名配额耗尽时会走快照分支，这也是页面真实的一态，
由 --allow-snapshot 决定是否接受。默认要求实时数据，避免报告插图与文字对不上。
"""
import subprocess
import sys
from pathlib import Path

from PIL import Image

BUILD = Path(__file__).resolve().parent.parent
PROTO = BUILD / "dist" / "RepoPulse原型.html"
SHOTS = BUILD / "shots"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

# 页面 .page 宽 880px + 左右 padding，取 2x 缩放后约 1760px
WIDTH = 880
SCALE = 2
# 给足高度，截完按内容自动裁剪；高度给不够会把页脚（配额行）切掉
WINDOW_H = 1800

CASES = [
    ("a3_proto_main", "public-apis/public-apis"),
    ("a3_proto_archived", "atom/atom"),
]


def shoot(name, repo):
    """截一张图。

    不在截图前额外跑一遍页面做预检——那等于把配额消耗翻倍（每张图要 4 个核心请求）。
    是否拍到实时数据，由图里的「数据来自 GitHub 实时接口」标记与配额行共同决定，
    配额够不够则用免费的 /rate_limit 判断。
    """
    url = f"file://{PROTO}?repo={repo}"
    raw = SHOTS / f"_{name}_raw.png"
    subprocess.run([
        CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
        "--blink-settings=preferredColorScheme=1",  # 报告插图一律浅色，不跟随系统
        f"--force-device-scale-factor={SCALE}",
        f"--screenshot={raw}", f"--window-size={WIDTH},{WINDOW_H}",
        "--virtual-time-budget=15000",
        url,
    ], capture_output=True, check=False)
    if not raw.exists():
        raise SystemExit(f"{name}: 截图失败")
    return raw


def trim_white(path, tol=6):
    """裁掉底部空白，留 24px 边距（2x 缩放后）。"""
    img = Image.open(path).convert("RGB")
    w, h = img.size
    px = img.load()
    bottom = h - 1
    while bottom > 0:
        row_has = False
        for x in range(0, w, 4):
            r, g, b = px[x, bottom]
            if abs(r - 255) > tol or abs(g - 255) > tol or abs(b - 255) > tol:
                row_has = True
                break
        if row_has:
            break
        bottom -= 1
    return img.crop((0, 0, w, min(h, bottom + 24)))


def core_quota():
    """读匿名核心配额。这个端点不计入配额，可以随便打。"""
    import json
    import urllib.request
    req = urllib.request.Request(
        "https://api.github.com/rate_limit",
        headers={"Accept": "application/vnd.github+json",
                 "User-Agent": "proto-shots/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)["resources"]["core"]
    except Exception as e:
        print(f"  读取配额失败：{e}")
        return None


def main():
    # 两张图各 4 个核心请求，加上页面自身可能的额外请求，留到 12 比较稳
    need = 12
    q = core_quota()
    if q is not None:
        print(f"  匿名核心配额 {q['remaining']}/{q['limit']}")
        if q["remaining"] < need:
            raise SystemExit(
                f"  配额不足（需要 {need}），当前只剩 {q['remaining']}。"
                "等重置后再跑；或加 --force 强行拍（大概率拍到快照分支）。")
    elif "--force" not in sys.argv:
        raise SystemExit("  无法读取配额，加 --force 可强行拍摄")
    for name, repo in CASES:
        raw = shoot(name, repo)
        img = trim_white(raw)
        out = SHOTS / f"{name}.png"
        img.save(out, "PNG")
        raw.unlink(missing_ok=True)
        print(f"  {out.name}  {img.size[0]}x{img.size[1]}  {out.stat().st_size // 1024}KB")


if __name__ == "__main__":
    main()
