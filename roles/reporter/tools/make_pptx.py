#!/usr/bin/env python3
"""Build a .pptx from a JSON deck spec and a theme (skills/pick-template/templates/pptx/<name>.json). Needs python-pptx.

Usage:
  python make_pptx.py deck.json out.pptx [--theme <name or path>] [--templates <dir>]

Deck spec:
  {"title": "...", "date": "2026-12-05", "theme": "default",
   "slides": [
     {"layout": "title",    "title": "...", "subtitle": "..."},
     {"layout": "section",  "title": "..."},
     {"layout": "bullets",  "title": "...", "bullets": ["點", ["子點", "子點"], "點"]},
     {"layout": "kpis",     "title": "...", "items": [{"label": "...", "value": "...", "delta": "+1.2%", "dir": "up|down"}]},
     {"layout": "table",    "title": "...", "columns": ["a", "b"], "rows": [["1", "2"]], "num_cols": [1]},
     {"layout": "image",    "title": "...", "image": "chart.png", "caption": "..."},
     {"layout": "sources",  "title": "資料來源", "bullets": ["..."]}
   ]}
Every slide may carry "notes" (speaker notes). Unknown layouts are an error, not silently skipped.
After saving, the file is reopened to make sure it is a valid presentation.
"""
import argparse
import json
import sys
from pathlib import Path

try:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Inches, Pt
except ImportError:
    sys.exit("python-pptx is not installed: pip install python-pptx")

HERE = Path(__file__).resolve().parent


def rgb(h):
    return RGBColor.from_string(h.lstrip("#").upper())


class Deck:
    def __init__(self, theme, spec):
        self.t, self.spec = theme, spec
        self.prs = Presentation()
        self.prs.slide_width = Inches(theme["size"]["width_in"])
        self.prs.slide_height = Inches(theme["size"]["height_in"])
        self.W, self.H = theme["size"]["width_in"], theme["size"]["height_in"]
        self.n = 0

    # -- primitives
    def slide(self):
        s = self.prs.slides.add_slide(self.prs.slide_layouts[6])  # blank
        bg = s.background.fill
        bg.solid()
        bg.fore_color.rgb = rgb(self.t["colors"]["bg"])
        self.n += 1
        return s

    def text(self, s, x, y, w, h, txt, size, color="text", bold=False, font="body", align=None):
        tb = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        tf = tb.text_frame
        tf.word_wrap = True
        lines = txt if isinstance(txt, list) else [txt]
        for i, line in enumerate(lines):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            r = p.add_run()
            r.text = str(line)
            f = r.font
            f.size, f.bold, f.name = Pt(size), bold, self.t["fonts"][font]
            f.color.rgb = rgb(self.t["colors"][color])
            if align:
                p.alignment = align
        return tb

    def rect(self, s, x, y, w, h, color):
        from pptx.enum.shapes import MSO_SHAPE
        r = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
        r.fill.solid()
        r.fill.fore_color.rgb = rgb(self.t["colors"][color])
        r.line.fill.background()
        return r

    def header(self, s, title):
        self.rect(s, 0.6, 0.55, 0.12, 0.7, "accent")
        self.text(s, 0.9, 0.45, self.W - 1.5, 0.9, title, self.t["sizes"]["title"], bold=True, font="title")

    def footer(self, s):
        f = self.t.get("footer", "").format(title=self.spec.get("title", ""), date=self.spec.get("date", ""))
        self.text(s, 0.6, self.H - 0.5, self.W - 2, 0.35, f, self.t["sizes"]["small"], "muted")
        self.text(s, self.W - 1.2, self.H - 0.5, 0.7, 0.35, str(self.n), self.t["sizes"]["small"], "muted",
                  align=PP_ALIGN.RIGHT)

    def notes(self, s, sd):
        if sd.get("notes"):
            s.notes_slide.notes_text_frame.text = sd["notes"]

    # -- layouts
    def l_title(self, sd):
        s = self.slide()
        self.rect(s, 0, 0, 0.35, self.H, "accent")
        self.text(s, 1.0, 2.4, self.W - 2, 1.4, sd["title"], self.t["sizes"]["cover_title"], bold=True, font="title")
        if sd.get("subtitle"):
            self.text(s, 1.0, 3.9, self.W - 2, 1.0, sd["subtitle"], self.t["sizes"]["subtitle"], "muted")
        self.text(s, 1.0, self.H - 1.2, self.W - 2, 0.5, self.spec.get("date", ""), self.t["sizes"]["small"], "muted")
        return s

    def l_section(self, sd):
        s = self.slide()
        self.rect(s, 0, 0, self.W, self.H, "subtle")
        self.rect(s, 1.0, 3.0, 0.12, 1.2, "accent")
        self.text(s, 1.3, 3.0, self.W - 2.5, 1.2, sd["title"], self.t["sizes"]["cover_title"], bold=True, font="title")
        return s

    def l_bullets(self, sd, size=None):
        size = size or self.t["sizes"]["body"]
        s = self.slide()
        self.header(s, sd["title"])
        tb = s.shapes.add_textbox(Inches(0.9), Inches(1.6), Inches(self.W - 1.8), Inches(self.H - 2.4))
        tf = tb.text_frame
        tf.word_wrap = True
        first = True
        for b in sd.get("bullets", []):
            for lvl, item in ([(0, b)] if not isinstance(b, list) else [(1, x) for x in b]):
                p = tf.paragraphs[0] if first else tf.add_paragraph()
                first = False
                r = p.add_run()
                r.text = ("• " if lvl == 0 else "– ") + str(item)
                p.level = lvl
                p.space_after = Pt(8)
                f = r.font
                f.size = Pt(size - 2 * lvl)
                f.name = self.t["fonts"]["body"]
                f.color.rgb = rgb(self.t["colors"]["text" if lvl == 0 else "muted"])
        return s

    def l_kpis(self, sd):
        s = self.slide()
        self.header(s, sd["title"])
        items = sd.get("items", [])
        if not items:
            raise ValueError("kpis slide needs items")
        cols = min(len(items), 4)
        gap, w = 0.3, (self.W - 1.8 - 0.3 * (min(len(items), 4) - 1)) / cols
        for i, it in enumerate(items):
            r, c = divmod(i, cols)
            x, y = 0.9 + c * (w + gap), 1.8 + r * 2.3
            self.rect(s, x, y, w, 2.0, "subtle")
            self.text(s, x + 0.2, y + 0.15, w - 0.4, 0.45, it.get("label", ""), self.t["sizes"]["small"] + 2, "muted")
            self.text(s, x + 0.2, y + 0.6, w - 0.4, 0.8, str(it.get("value", "")), self.t["sizes"]["kpi_value"], bold=True)
            if it.get("delta"):
                col = {"up": "ok", "down": "risk"}.get(it.get("dir"), "muted")
                self.text(s, x + 0.2, y + 1.45, w - 0.4, 0.45, str(it["delta"]), self.t["sizes"]["small"] + 2, col)
        return s

    def l_table(self, sd):
        s = self.slide()
        self.header(s, sd["title"])
        cols, rows = sd["columns"], sd.get("rows", [])
        numc = set(sd.get("num_cols", []))
        h = min(0.45 * (len(rows) + 1), self.H - 2.4)
        tbl = s.shapes.add_table(len(rows) + 1, len(cols), Inches(0.9), Inches(1.7), Inches(self.W - 1.8), Inches(h)).table
        for ri, row in enumerate([cols] + rows):
            for ci, val in enumerate(row):
                cell = tbl.cell(ri, ci)
                cell.text = "" if val is None else str(val)
                cell.fill.solid()
                cell.fill.fore_color.rgb = rgb(self.t["colors"]["subtle" if ri == 0 else "bg"])
                for p in cell.text_frame.paragraphs:
                    if ci in numc:
                        p.alignment = PP_ALIGN.RIGHT
                    for r in p.runs:
                        r.font.size = Pt(self.t["sizes"]["table"])
                        r.font.name = self.t["fonts"]["body"]
                        r.font.bold = ri == 0
                        r.font.color.rgb = rgb(self.t["colors"]["muted" if ri == 0 else "text"])
        return s

    def l_image(self, sd):
        s = self.slide()
        self.header(s, sd["title"])
        img = Path(sd["image"])
        if not img.is_absolute():
            img = Path(self.spec["_dir"]) / img
        if not img.exists():
            raise FileNotFoundError(f"image not found: {img}")
        pic = s.shapes.add_picture(str(img), Inches(0.9), Inches(1.6), height=Inches(self.H - 2.8))
        if pic.width > Inches(self.W - 1.8):  # keep inside the slide
            ratio = Inches(self.W - 1.8) / pic.width
            pic.width, pic.height = int(pic.width * ratio), int(pic.height * ratio)
        if sd.get("caption"):
            self.text(s, 0.9, self.H - 1.1, self.W - 1.8, 0.5, sd["caption"], self.t["sizes"]["small"], "muted")
        return s

    def l_sources(self, sd):
        return self.l_bullets({**sd, "title": sd.get("title", "資料來源")}, size=self.t["sizes"]["small"] + 2)

    def build(self):
        for i, sd in enumerate(self.spec["slides"], 1):
            fn = getattr(self, "l_" + sd.get("layout", ""), None)
            if not fn:
                raise ValueError(f"slide {i}: unknown layout {sd.get('layout')!r}")
            s = fn(sd)
            if sd.get("layout") not in ("title", "section"):
                self.footer(s)
            self.notes(s, sd)


def main():
    for s_ in (sys.stdout, sys.stderr):
        s_.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("out")
    ap.add_argument("--theme", help="theme name in --templates, or a path to a theme .json")
    ap.add_argument("--templates", default=str(HERE.parent / "skills" / "pick-template" / "templates" / "pptx"))
    a = ap.parse_args()
    spec = json.loads(Path(a.spec).read_text(encoding="utf-8"))
    spec["_dir"] = str(Path(a.spec).resolve().parent)
    name = a.theme or spec.get("theme") or "default"
    tp = Path(name) if name.endswith(".json") else Path(a.templates) / f"{name}.json"
    if not tp.exists():
        sys.exit(f"theme not found: {tp}")
    theme = json.loads(tp.read_text(encoding="utf-8"))
    d = Deck(theme, spec)
    d.build()
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    d.prs.save(out)
    n = len(Presentation(str(out)).slides)  # reopen: proves the file is valid
    print(json.dumps({"out": out.resolve().as_posix(), "slides": n, "theme": f"{theme['name']} v{theme.get('version')}"},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
