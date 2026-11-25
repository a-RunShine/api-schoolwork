#!/usr/bin/env python3
"""重新打包作业提交 zip。

把 build/ 下的交付物同步进 提交/第N次实验_*.zip，并保持原有的目录结构：
    第N次实验_何东波_202430703090/
        README.md  GLOSSARY.md  RepoPulse原型.html
        docs/adr/*.md  data/*.json  src/*.py  shots/*.png  报告/*.docx|pdf

每次都从 build/ 重新生成，因此可重复执行；报告文件名保持原样（不改时间戳以外的东西）。
"""
import sys
import zipfile
from pathlib import Path

ROOT = Path("/Users/sunshine/Desktop/EVERYTHING/api-development")
BUILD = ROOT / "build"
DIST = BUILD / "dist"
SUBMIT = ROOT / "提交"

NAME = "何东波_202430703090"
SRC_ROOT = "build/src"


def payload(exp_no):
    """返回 [(zip 内相对路径, 磁盘绝对路径)]。"""
    top = f"第{exp_no}次实验_{NAME}"
    items = [
        (f"{top}/README.md", ROOT / "README.md"),
        (f"{top}/GLOSSARY.md", ROOT / "GLOSSARY.md"),
    ]
    if exp_no == 3:
        items.append((f"{top}/RepoPulse原型.html", DIST / "RepoPulse原型.html"))
    for p in sorted((ROOT / "docs" / "adr").glob("*.md")):
        items.append((f"{top}/docs/adr/{p.name}", p))
    for p in sorted((BUILD / "data").glob("*.json")):
        items.append((f"{top}/data/{p.name}", p))
    for p in sorted((BUILD / "src").glob("*.py")):
        items.append((f"{top}/src/{p.name}", p))
    for p in sorted((BUILD / "src" / "docgen").glob("*.py")):
        items.append((f"{top}/src/docgen/{p.name}", p))
    for p in sorted((BUILD / "shots").glob("*.png")):
        if p.name.startswith("_"):
            continue
        items.append((f"{top}/shots/{p.name}", p))
    for ext in ("docx", "pdf"):
        for p in sorted(DIST.glob(f"第{exp_no}次实验*{NAME}*.{ext}")):
            if p.name.startswith("_") or p.name.endswith(".html"):
                continue
            items.append((f"{top}/报告/{p.name}", p))
    return items


def build(exp_no, out):
    missing = [str(s) for _, s in payload(exp_no) if not s.exists()]
    if missing:
        raise SystemExit("缺失文件：\n  " + "\n  ".join(missing))
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for arc, src in payload(exp_no):
            z.write(src, arc)
    return out


def main():
    targets = [int(a) for a in sys.argv[1:]] or [1, 2, 3]
    SUBMIT.mkdir(exist_ok=True)
    for n in targets:
        out = SUBMIT / f"第{n}次实验_{NAME}.zip"
        build(n, out)
        with zipfile.ZipFile(out) as z:
            print(f"  {out.name}  {out.stat().st_size // 1024}KB  {len(z.namelist())} files")


if __name__ == "__main__":
    main()
