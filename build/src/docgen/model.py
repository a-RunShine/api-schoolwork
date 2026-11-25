#!/usr/bin/env python3
"""内容模型：文档的唯一数据源。

同一份块序列分别交给 docx 渲染器和 HTML 渲染器，保证两种交付物内容一致。
块类型：cover / h1 / h2 / h3 / p / bullet / code / image / table / pagebreak / note
"""
from pathlib import Path

from PIL import Image

# A4 可用正文高度 246mm，扣除图题与段间距约留 235mm
MAX_FIG_HEIGHT_CM = 12.0


def split_tall_image(path, width_cm, max_h_cm=MAX_FIG_HEIGHT_CM):
    """把过高的截图切成若干页高的片段。

    切点选择原则：在目标位置附近的窗口内，找墨迹最少的行。
    纯白色行优先；若整个窗口都是密排文本（例如连续的 JSON 行），
    则退而取两行之间的窄缝，避免把某一行从中间切断。
    """
    img = Image.open(path).convert("RGB")
    w, h = img.size
    shown_h_cm = width_cm * h / w
    if shown_h_cm <= max_h_cm:
        return [path]

    px = img.load()
    x0, x1 = int(w * 0.08), int(w * 0.92)
    step = max(1, (x1 - x0) // 220)

    def ink(y):
        return sum(1 for x in range(x0, x1, step) if px[x, y] != (255, 255, 255))

    px_per_cm = w / width_cm
    seg_px = int(max_h_cm * px_per_cm)

    cuts = [0]
    cursor = 0
    while cursor + seg_px < h - 20:
        ideal = cursor + seg_px
        window = int(seg_px * 0.18)
        lo = max(cursor + seg_px // 2, ideal - window)
        hi = min(h - 2, ideal + window)
        best_y, best_score = ideal, None
        for y in range(lo, hi):
            score = ink(y)
            if best_score is None or score < best_score:
                best_score, best_y = score, y
                if score == 0:
                    # 找到首个纯白行即停，偏好靠近理想位置的那一段
                    break
        cuts.append(best_y)
        cursor = best_y
    cuts.append(h)

    outdir = path.parent / "_parts"
    outdir.mkdir(exist_ok=True)
    out = []
    for i in range(len(cuts) - 1):
        top, bottom = cuts[i], cuts[i + 1]
        if bottom - top < 20:
            continue
        part_path = outdir / f"{path.stem}__p{i + 1}{path.suffix}"
        img.crop((0, top, w, bottom)).save(part_path)
        out.append(part_path)
    return out or [path]


SONG = "宋体"
HEI = "黑体"
MONO = "Consolas"
KAI = "华文行楷"


class Model:
    def __init__(self, title, modern_cover=False, info=None):
        self.title = title
        self.modern_cover = modern_cover
        self.info = info or {}
        self.blocks = []

    def cover(self):
        self.blocks.append({"type": "cover"})
        return self

    def h1(self, t):
        self.blocks.append({"type": "h1", "text": t})
        return self

    def h2(self, t):
        self.blocks.append({"type": "h2", "text": t})
        return self

    def h3(self, t):
        self.blocks.append({"type": "h3", "text": t})
        return self

    def p(self, t, indent=True):
        self.blocks.append({"type": "p", "text": t, "indent": indent})
        return self

    def bullet(self, t):
        self.blocks.append({"type": "bullet", "text": t})
        return self

    def code(self, t, caption=None):
        self.blocks.append({"type": "code", "text": t, "caption": caption})
        return self

    def image(self, path, caption=None, width_cm=15.5):
        """长截图按可用版面高度自动切分，避免整块被推到下一页留下空白。"""
        path = Path(path)
        parts = split_tall_image(path, width_cm) if path.exists() else [path]
        self.blocks.append({"type": "image", "path": str(path),
                            "caption": caption, "width_cm": width_cm,
                            "parts": [str(x) for x in parts]})
        return self

    def table(self, headers, rows, widths=None, caption=None):
        self.blocks.append({"type": "table", "headers": headers,
                            "rows": [[str(c) for c in r] for r in rows],
                            "widths": widths, "caption": caption})
        return self

    def pagebreak(self):
        self.blocks.append({"type": "pagebreak"})
        return self

    def note(self, t):
        self.blocks.append({"type": "note", "text": t})
        return self
