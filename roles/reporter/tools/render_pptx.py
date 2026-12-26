#!/usr/bin/env python3
"""Render or convert a deck with the local Microsoft PowerPoint (Windows, COM). Replaces LibreOffice + Poppler.

Usage:
  python render_pptx.py png  deck.pptx [--out DIR] [--width 1600] [--grid] [--cols 3]
  python render_pptx.py pdf  deck.pptx [--out deck.pdf]
  python render_pptx.py pptx old.ppt   [--out old.pptx]

png   One PNG per slide: DIR/slide-01.png, slide-02.png ... (default DIR: <deck dir>/<stem>.render/).
      Old slide-*.png in DIR are deleted first, so a rerun after edits never shows stale slides.
      --grid also writes DIR/grid.jpg (or grid-1.jpg, grid-2.jpg ...): labeled thumbnails, hidden slides marked.
      Prints the absolute path of every image: open them one by one to check overflow, overlap, wrapping.
pdf   Whole deck to PDF (default: next to the deck).
pptx  Convert anything PowerPoint opens (.ppt, .pptx, .potx, .odp) to .pptx (default: next to the input).

What is rendered is what the user's PowerPoint shows: real fonts (Microsoft JhengHei etc.), no substitution.
The deck is opened read-only and never changed. Renders are QA output, not deliverables.
Exit 2 = PowerPoint is not available on this machine: skip visual QA and say so in result.
"""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

PS1 = Path(__file__).with_name("render_pptx.ps1")
MAX_COLS = 6
THUMB_W = 400
PAD = 20


def run_ps(mode: str, src: Path, out: Path, width: int) -> list[str]:
    shell = shutil.which("powershell") or shutil.which("pwsh")
    if sys.platform != "win32" or not shell:
        print("Error: PowerPoint rendering needs Windows + PowerShell", file=sys.stderr)
        sys.exit(2)
    cmd = [shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(PS1),
           "-Mode", mode, "-In", str(src), "-Out", str(out), "-Width", str(width)]
    r = subprocess.run(cmd, capture_output=True, timeout=900)
    stdout = r.stdout.decode("utf-8", "replace")
    stderr = r.stderr.decode("utf-8", "replace")
    if r.returncode != 0:
        msg = (stderr or stdout).strip()
        if "80040154" in msg:  # REGDB_E_CLASSNOTREG: no PowerPoint COM class on this machine
            print("Error: Microsoft PowerPoint is not installed or not registered", file=sys.stderr)
            sys.exit(2)
        print(f"Error: PowerPoint {mode} failed:\n{msg}", file=sys.stderr)
        sys.exit(1)
    return [line for line in stdout.splitlines() if line.strip()]


def make_grids(slides: list[tuple[Path, str]], cols: int, out_dir: Path) -> list[Path]:
    from PIL import Image, ImageDraw, ImageFont

    for old in out_dir.glob("grid*.jpg"):
        old.unlink()
    with Image.open(slides[0][0]) as im:
        th = int(THUMB_W * im.height / im.width)
    font_size = 28
    try:
        font = ImageFont.load_default(size=font_size)
    except TypeError:
        font = ImageFont.load_default()
    cell_h = font_size + 12 + th
    per_grid = cols * (cols + 1)
    chunks = [slides[i:i + per_grid] for i in range(0, len(slides), per_grid)]
    files = []
    for ci, chunk in enumerate(chunks):
        rows = (len(chunk) + cols - 1) // cols
        grid = Image.new("RGB", (cols * THUMB_W + (cols + 1) * PAD, rows * cell_h + (rows + 1) * PAD), "white")
        draw = ImageDraw.Draw(grid)
        for i, (path, label) in enumerate(chunk):
            x = PAD + (i % cols) * (THUMB_W + PAD)
            y = PAD + (i // cols) * (cell_h + PAD)
            draw.text((x, y), label, fill="#b00020" if "hidden" in label else "black", font=font)
            with Image.open(path) as im:
                im = im.convert("RGB")
                im.thumbnail((THUMB_W, th))
                grid.paste(im, (x, y + font_size + 12))
            draw.rectangle([x - 1, y + font_size + 11, x + THUMB_W, y + font_size + 12 + th], outline="#999999")
        name = "grid.jpg" if len(chunks) == 1 else f"grid-{ci + 1}.jpg"
        grid.save(out_dir / name, quality=92)
        files.append((out_dir / name).resolve())
    return files


def main():
    for stream in (sys.stdout, sys.stderr):  # Chinese paths must print even without PYTHONUTF8=1
        stream.reconfigure(encoding="utf-8", errors="replace")
    ap =argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["png", "pdf", "pptx"])
    ap.add_argument("input")
    ap.add_argument("--out", help="png: output folder; pdf/pptx: output file")
    ap.add_argument("--width", type=int, default=1600, help="png width in px (default 1600)")
    ap.add_argument("--grid", action="store_true", help="png: also write a labeled thumbnail grid")
    ap.add_argument("--cols", type=int, default=3, help=f"grid columns (default 3, max {MAX_COLS})")
    a = ap.parse_args()

    src = Path(a.input).resolve()
    if not src.is_file():
        print(f"Error: not found: {src}", file=sys.stderr)
        sys.exit(1)

    if a.mode == "png":
        out = Path(a.out).resolve() if a.out else src.with_name(src.stem + ".render")
        lines = run_ps("png", src, out, a.width)
        slides = []
        for line in lines:
            n, hidden, path = line.split("\t", 2)
            slides.append((Path(path), f"{n} (hidden)" if hidden == "1" else n))
            print(Path(path).resolve())
        if not slides:
            print("Error: deck has no slides", file=sys.stderr)
            sys.exit(1)
        if a.grid:
            for g in make_grids(slides, max(1, min(a.cols, MAX_COLS)), out):
                print(g)
    else:
        ext = "." + a.mode
        out = Path(a.out).resolve() if a.out else src.with_suffix(ext)
        if a.mode == "pptx" and out == src:
            print("Error: output would overwrite the input; pass --out", file=sys.stderr)
            sys.exit(1)
        out.parent.mkdir(parents=True, exist_ok=True)
        run_ps(a.mode, src, out, a.width)
        if not out.is_file():
            print(f"Error: PowerPoint reported success but {out} is missing", file=sys.stderr)
            sys.exit(1)
        print(out)


if __name__ == "__main__":
    main()
