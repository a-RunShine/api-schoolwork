#!/usr/bin/env python3
"""把内容模型渲染成 docx（使用学院模板底版）与 HTML（供 Chrome 打印为 PDF）。

docx 用宋体/黑体等 Windows 字体名，交作业后在 Word 中打开即为标准样式；
HTML 用 macOS 上可用的等价字体，由 Chrome 打印出正确排版的 PDF。
"""
import html as H
import re
import subprocess
from pathlib import Path

import docx
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

TEMPLATE = Path("/Users/sunshine/Desktop/计组实验报告/实验报告X+学号+姓名.docx")
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

SONG = "宋体"
HEI = "黑体"
MONO = "Consolas"
KAI = "华文行楷"
GREY = RGBColor(0x5B, 0x64, 0x72)


def set_run(run, name=SONG, size=12, bold=False, color=None):
    run.font.name = name
    run.font.size = Pt(size)
    run.bold = bold
    if color:
        run.font.color.rgb = color
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    for attr in ("w:eastAsia", "w:ascii", "w:hAnsi"):
        rfonts.set(qn(attr), name)


def shade(paragraph, hex_fill):
    pPr = paragraph._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:fill"), hex_fill)
    pPr.append(shd)


def border_bottom(paragraph, color="D8DCE3", sz=6):
    pPr = paragraph._p.get_or_add_pPr()
    pbdr = OxmlElement("w:pBdr")
    b = OxmlElement("w:bottom")
    b.set(qn("w:val"), "single")
    b.set(qn("w:sz"), str(sz))
    b.set(qn("w:space"), "1")
    b.set(qn("w:color"), color)
    pbdr.append(b)
    pPr.append(pbdr)


def table_borders(table, color="A9B0BA", sz=4):
    tblPr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), str(sz))
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), color)
        borders.append(el)
    tblPr.append(borders)


def rich(paragraph, text, name, size, color=None):
    """把 **强调** 转成加粗 run。"""
    for i, seg in enumerate(text.split("**")):
        if not seg:
            continue
        set_run(paragraph.add_run(seg), name, size, i % 2 == 1, color)


# ---------------------------------------------------------------- docx
class DocxRenderer:
    def __init__(self, model):
        self.m = model
        self.d = docx.Document(str(TEMPLATE))
        self._clear_template()
        self.fig_no = 0

    def _clear_template(self):
        body = self.d.element.body
        for child in list(body):
            if child.tag == qn("w:tbl"):
                body.remove(child)
        for p in list(self.d.paragraphs):
            p._p.getparent().remove(p._p)

    def render(self, out: Path):
        for b in self.m.blocks:
            getattr(self, f"_r_{b['type']}")(b)
        out.parent.mkdir(parents=True, exist_ok=True)
        self.d.save(str(out))
        return out

    # -- 块渲染 --
    def _r_cover(self, b):
        info = self.m.info
        d = self.d
        for _ in range(3):
            d.add_paragraph()
        if self.m.modern_cover:
            p = d.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            set_run(p.add_run(info["school"]), HEI, 30, True)
            p = d.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            set_run(p.add_run("实 验 报 告"), HEI, 20)
            p = d.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            set_run(p.add_run("EXPERIMENT  REPORT"), "Helvetica Neue", 10, False, GREY)
            for _ in range(2):
                d.add_paragraph()
            p = d.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            set_run(p.add_run(info["course"]), HEI, 16, True)
            p = d.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            set_run(p.add_run(info["year"]), SONG, 11, False, GREY)
        else:
            p = d.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            set_run(p.add_run(info["school"]), KAI, 48)
            p = d.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            set_run(p.add_run("实验报告"), HEI, 26, True)
            p = d.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            set_run(p.add_run(info["year"]), SONG, 18)

        for _ in range(3):
            d.add_paragraph()
        for label, value in [
            ("课程名称", info["course"]), ("学院", info["college"]),
            ("专业", info["major"]), ("年级班级", f"{info['grade']}    {info['cls']}班"),
            ("学号", info["sid"]), ("姓名", info["name"]),
            ("实验日期", info["date"]),
        ]:
            p = d.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_after = Pt(10)
            set_run(p.add_run(f"{label}：{value}"), SONG, 15)
        self._pagebreak()

    def _r_h1(self, b):
        p = self.d.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(6)
        p.paragraph_format.space_after = Pt(12)
        set_run(p.add_run(b["text"]), HEI, 16, True)

    def _r_h2(self, b):
        p = self.d.add_paragraph()
        p.paragraph_format.space_before = Pt(14)
        p.paragraph_format.space_after = Pt(8)
        p.paragraph_format.keep_with_next = True
        set_run(p.add_run(b["text"]), HEI, 14, True)
        border_bottom(p)

    def _r_h3(self, b):
        p = self.d.add_paragraph()
        p.paragraph_format.space_before = Pt(10)
        p.paragraph_format.space_after = Pt(6)
        p.paragraph_format.keep_with_next = True
        set_run(p.add_run(b["text"]), HEI, 12, True)

    def _r_p(self, b):
        p = self.d.add_paragraph()
        pf = p.paragraph_format
        pf.line_spacing = 1.5
        pf.space_after = Pt(6)
        if b["indent"]:
            pf.first_line_indent = Pt(24)
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        rich(p, b["text"], SONG, 12)

    def _r_bullet(self, b):
        p = self.d.add_paragraph()
        pf = p.paragraph_format
        pf.line_spacing = 1.5
        pf.left_indent = Pt(24)
        pf.first_line_indent = Pt(-12)
        pf.space_after = Pt(3)
        rich(p, b["text"], SONG, 12)

    def _r_note(self, b):
        p = self.d.add_paragraph()
        pf = p.paragraph_format
        pf.left_indent = Pt(18)
        pf.space_after = Pt(8)
        pf.line_spacing = 1.3
        rich(p, b["text"], SONG, 10.5, GREY)

    def _r_code(self, b):
        if b["caption"]:
            cp = self.d.add_paragraph()
            cp.paragraph_format.space_before = Pt(6)
            cp.paragraph_format.space_after = Pt(2)
            set_run(cp.add_run(b["caption"]), SONG, 10, False, GREY)
        for line in b["text"].split("\n"):
            p = self.d.add_paragraph()
            pf = p.paragraph_format
            pf.line_spacing = 1.0
            pf.space_before = Pt(0)
            pf.space_after = Pt(0)
            pf.left_indent = Pt(8)
            shade(p, "F6F7F9")
            set_run(p.add_run(line if line else " "), MONO, 9)
        sp = self.d.add_paragraph()
        sp.paragraph_format.space_after = Pt(0)
        sp.paragraph_format.line_spacing = 0.6

    def _r_image(self, b):
        parts = b.get("parts") or [b["path"]]
        for pth in parts:
            p = self.d.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.space_after = Pt(4)
            p.add_run().add_picture(pth, width=Cm(b["width_cm"]))
        if b["caption"]:
            cp = self.d.add_paragraph()
            cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
            cp.paragraph_format.space_after = Pt(12)
            set_run(cp.add_run(b["caption"]), SONG, 10, False, GREY)

    def _r_table(self, b):
        if b["caption"]:
            cp = self.d.add_paragraph()
            cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
            cp.paragraph_format.space_before = Pt(8)
            cp.paragraph_format.space_after = Pt(4)
            cp.paragraph_format.keep_with_next = True
            set_run(cp.add_run(b["caption"]), SONG, 10, False, GREY)
        t = self.d.add_table(rows=1, cols=len(b["headers"]))
        table_borders(t)
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        for i, h in enumerate(b["headers"]):
            cell = t.rows[0].cells[i]
            cell.text = ""
            para = cell.paragraphs[0]
            para.alignment = WD_ALIGN_PARAGRAPH.CENTER
            para.paragraph_format.space_after = Pt(2)
            set_run(para.add_run(h), HEI, 10.5, True)
            shade(para, "F4F6F9")
        for row in b["rows"]:
            cells = t.add_row().cells
            for i, v in enumerate(row):
                cells[i].text = ""
                para = cells[i].paragraphs[0]
                para.paragraph_format.space_after = Pt(2)
                set_run(para.add_run(v), SONG, 10.5)
        if b["widths"]:
            for r in t.rows:
                for i, w in enumerate(b["widths"]):
                    r.cells[i].width = Cm(w)
        sp = self.d.add_paragraph()
        sp.paragraph_format.space_after = Pt(4)

    def _r_pagebreak(self, b):
        self._pagebreak()

    def _pagebreak(self):
        self.d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)


# ---------------------------------------------------------------- html
HTML_HEAD = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<title>{title}</title><style>
@page {{ size: A4; margin: 25.4mm 31.8mm 25.4mm 31.8mm; }}
* {{ box-sizing: border-box; }}
body {{ font-family: "Songti SC", "STSong", serif; font-size: 12pt; line-height: 1.75;
        color: #1a1a1a; margin: 0; }}
.cover {{ page-break-after: always; text-align: center; padding-top: 58mm; }}
.cover .school {{ font-family: "Xingkai SC", "Kaiti SC", serif; font-size: 34pt; letter-spacing: 2px; }}
.cover .school-modern {{ font-family: "Heiti SC", sans-serif; font-size: 26pt; font-weight: bold; }}
.cover .rtitle {{ font-family: "Heiti SC", sans-serif; font-size: 22pt; font-weight: bold;
                 margin-top: 10mm; letter-spacing: 4px; }}
.cover .sub {{ font-family: "Heiti SC", sans-serif; font-size: 10pt; letter-spacing: 3px;
              color: #8b93a1; margin-top: 4mm; }}
.cover .course {{ font-family: "Heiti SC", sans-serif; font-size: 15pt; font-weight: bold; margin-top: 6mm; }}
.cover .year {{ font-size: 11pt; color: #5b6472; margin-top: 3mm; }}
.cover .fields {{ margin-top: 34mm; }}
.cover .fields div {{ font-size: 13pt; margin: 5.5mm 0; }}
h1 {{ font-family: "Heiti SC", sans-serif; font-size: 16pt; font-weight: bold;
      text-align: center; margin: 0 0 8mm 0; }}
h2 {{ font-family: "Heiti SC", sans-serif; font-size: 14pt; font-weight: bold;
      margin: 9mm 0 4mm 0; padding-bottom: 1.6mm; border-bottom: 0.5pt solid #d8dce3;
      page-break-after: avoid; }}
h3 {{ font-family: "Heiti SC", sans-serif; font-size: 12pt; font-weight: bold;
      margin: 6mm 0 2.5mm 0; page-break-after: avoid; }}
p {{ margin: 0 0 2.6mm 0; text-align: justify; }}
p.ind {{ text-indent: 2em; }}
ul {{ margin: 0 0 3mm 0; padding-left: 1.6em; }}
li {{ margin: 1.2mm 0; }}
.note {{ font-size: 10.5pt; color: #5b6472; margin: 2mm 0 3mm 0; padding-left: 1em; }}
pre {{ font-family: Menlo, monospace; font-size: 8.6pt; line-height: 1.45;
       background: #f6f7f9; border-left: 2pt solid #d8dce3; padding: 2.6mm 3mm;
       margin: 2mm 0 3mm 0; white-space: pre-wrap; word-break: break-all; }}
.cap {{ font-size: 10pt; color: #5b6472; margin: 1.5mm 0 3.5mm 0; text-align: center; }}
.cap.left {{ text-align: left; }}
.cap.tbl {{ page-break-after: avoid; margin-bottom: 1.2mm; }}
figure {{ margin: 3mm 0 2mm 0; text-align: center; }}
figure img {{ max-width: 100%; border: 0.5pt solid #e3e6ea; }}
table {{ width: 100%; border-collapse: collapse; margin: 1.5mm 0 2mm 0;
         font-size: 10.5pt; }}
thead {{ display: table-header-group; }}
th {{ background: #f4f6f9; font-family: "Heiti SC", sans-serif; font-weight: bold;
      border: 0.5pt solid #a9b0ba; padding: 1.8mm 2.2mm; text-align: center; }}
td {{ border: 0.5pt solid #a9b0ba; padding: 1.6mm 2.2mm; vertical-align: top; }}
tr {{ page-break-inside: avoid; }}
br.pb {{ page-break-after: always; }}
</style></head><body>"""


def esc(t):
    return H.escape(t)


def rich_html(t):
    out = []
    for i, seg in enumerate(t.split("**")):
        if not seg:
            continue
        out.append(f"<strong>{esc(seg)}</strong>" if i % 2 == 1 else esc(seg))
    return "".join(out)


class HtmlRenderer:
    def __init__(self, model):
        self.m = model

    def render(self, out: Path):
        info = self.m.info
        parts = [HTML_HEAD.format(title=esc(self.m.title))]
        for b in self.m.blocks:
            parts.append(getattr(self, f"_r_{b['type']}")(b))
        parts.append("</body></html>")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("\n".join(parts), encoding="utf-8")
        return out

    def _r_cover(self, b):
        i = self.m.info
        if self.m.modern_cover:
            head = (f'<div class="school-modern">{esc(i["school"])}</div>'
                    f'<div class="rtitle">实 验 报 告</div>'
                    f'<div class="sub">EXPERIMENT REPORT</div>'
                    f'<div class="course">{esc(i["course"])}</div>'
                    f'<div class="year">{esc(i["year"])}</div>')
        else:
            head = (f'<div class="school">{esc(i["school"])}</div>'
                    f'<div class="rtitle">实验报告</div>'
                    f'<div class="year" style="margin-top:6mm">{esc(i["year"])}</div>')
        fields = "".join(
            f"<div>{esc(k)}：{esc(v)}</div>" for k, v in [
                ("课程名称", i["course"]), ("学院", i["college"]),
                ("专业", i["major"]), ("年级班级", f"{i['grade']}    {i['cls']}班"),
                ("学号", i["sid"]), ("姓名", i["name"]), ("实验日期", i["date"]),
            ])
        return f'<div class="cover">{head}<div class="fields">{fields}</div></div>'

    def _r_h1(self, b):
        return f"<h1>{esc(b['text'])}</h1>"

    def _r_h2(self, b):
        return f"<h2>{esc(b['text'])}</h2>"

    def _r_h3(self, b):
        return f"<h3>{esc(b['text'])}</h3>"

    def _r_p(self, b):
        cls = ' class="ind"' if b["indent"] else ""
        return f"<p{cls}>{rich_html(b['text'])}</p>"

    def _r_bullet(self, b):
        return f"<ul><li>{rich_html(b['text'])}</li></ul>"

    def _r_note(self, b):
        return f'<div class="note">{rich_html(b["text"])}</div>'

    def _r_code(self, b):
        cap = f'<div class="cap left">{esc(b["caption"])}</div>' if b["caption"] else ""
        return f'{cap}<pre>{esc(b["text"])}</pre>'

    def _r_image(self, b):
        from urllib.parse import quote
        parts = []
        paths = b.get("parts") or [b["path"]]
        for i, pth in enumerate(paths):
            src = "file://" + quote(pth)
            w = f' style="width:{b["width_cm"]}cm"' if b["width_cm"] else ""
            parts.append(f'<figure><img src="{src}"{w}></figure>')
        cap = f'<div class="cap">{esc(b["caption"])}</div>' if b["caption"] else ""
        return "\n".join(parts) + cap

    def _r_table(self, b):
        cap = f'<div class="cap tbl">{esc(b["caption"])}</div>' if b["caption"] else ""
        head = "".join(f"<th>{esc(h)}</th>" for h in b["headers"])
        body = "".join(
            "<tr>" + "".join(f"<td>{esc(c)}</td>" for c in row) + "</tr>"
            for row in b["rows"])
        width = ""
        if b["widths"]:
            cols = "".join(f'<col style="width:{w / sum(b["widths"]) * 100:.1f}%">'
                           for w in b["widths"])
            width = f"<colgroup>{cols}</colgroup>"
        return f'{cap}<table>{width}<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'

    def _r_pagebreak(self, b):
        return '<br class="pb">'


def html_to_pdf(html_path: Path, pdf_path: Path):
    subprocess.run([
        CHROME, "--headless", "--disable-gpu", "--no-pdf-header-footer",
        "--virtual-time-budget=8000",
        f"--print-to-pdf={pdf_path}", f"file://{html_path}",
    ], capture_output=True, timeout=120)
    return pdf_path
