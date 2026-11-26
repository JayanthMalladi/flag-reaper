"""demo/render.py — turn the captured demo_session.json (asciicast v2) into a
viewable terminal GIF + MP4. Reads the real captured session (no fabrication),
renders it frame-by-frame on a fixed terminal screen with Pillow, then hands
the frames to ffmpeg.

Usage:
    .venv/Scripts/python.exe demo/render.py
Writes:
    demo/demo.gif   (viewable in any browser / chat)
    demo/demo.mp4   (for the submission)
"""
from __future__ import annotations
import json
import shutil
import subprocess
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
COLS, ROWS = 90, 24
CELL_W, CELL_H = 12, 22
FPS = 12

# A dark terminal look.
BG = (18, 18, 24)
FG = (225, 228, 235)
DIM = (150, 155, 165)
GREEN = (120, 220, 130)
AMBER = (240, 200, 120)


def load_font():
    candidates = [
        "C:/Windows/Fonts/Consola.ttf",
        "C:/Windows/Fonts/Consolas.ttf",
        "C:/Windows/Fonts/LucidaConsole.ttf",
        "C:/Windows/Fonts/CourNew.ttf",
    ]
    for c in candidates:
        if Path(c).exists():
            try:
                return ImageFont.truetype(c, CELL_H - 3)
            except Exception:
                pass
    return ImageFont.load_default()


def color_for(line: str) -> tuple:
    l = line.strip()
    if l.startswith("$ "):
        return GREEN
    if l.startswith("[ok") or "PR:" in l or "MERGED" in l or "archived" in l.lower():
        return AMBER
    if l.startswith("[PROBLEM") or l.startswith("[LIVE LOOP") or l.startswith(
        "[HOW TO SELF-HOST") or l.startswith("[restore]"):
        return AMBER
    if l.startswith("[exit") or l.startswith("[ok in"):
        return DIM
    return FG


def main():
    src = HERE / "demo_session.json"
    if not src.exists():
        raise SystemExit(f"no {src.name} — run record_demo.py first")
    cast = json.loads(src.read_text(encoding="utf-8"))
    events = [e for e in cast["stdout"] if e[1] == "o"]

    font = load_font()
    width = COLS * CELL_W
    height = ROWS * CELL_H

    # Build a full transcript (all output), then replay it in windows so the
    # terminal "scrolls" top-to-bottom over the capture's duration.
    full = []
    for e in events:
        full.append(e[2])
    text = "".join(full)
    lines_all = text.splitlines()
    lines_all = [ln[:COLS] for ln in lines_all]  # keep to the grid width

    if not lines_all:
        lines_all = ["(empty capture)"]

    # Timeline: spread the number of frames over a readable duration.
    total_lines = len(lines_all)
    n_frames = max(FPS, min(FPS * 30, total_lines * 3))  # ~30s @ 12fps ceiling
    frames_dir = HERE / "frames"
    frames_dir.mkdir(exist_ok=True)

    step = max(1, total_lines // (n_frames // 2))
    idx = 0
    made = 0
    while made < n_frames and idx <= total_lines:
        window = lines_all[max(0, idx - ROWS):idx]
        img = Image.new("RGB", (width, height), BG)
        d = ImageDraw.Draw(img)
        # fill blank lines first so the font background is uniform
        y = 0
        for r in range(ROWS):
            if r < len(window):
                ln = window[r]
                d.text((2, y + 2), ln, font=font, fill=color_for(ln))
            y += CELL_H
        img.save(frames_dir / f"f{made:04d}.png")
        made += 1
        idx += step
        if idx <= total_lines:
            time.sleep(0.02)

    # ffmpeg -> mp4 then gif
    mp4 = HERE / "demo.mp4"
    gif = HERE / "demo.gif"
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    subprocess.run([ffmpeg, "-y", "-framerate", str(FPS),
                    "-i", str(frames_dir / "f%04d.png"),
                    "-vf", "scale=iw*2:ih*2:flags=lanczos",
                    "-pix_fmt", "yuv420p", str(mp4)],
                   capture_output=True, text=True, timeout=300)
    subprocess.run([ffmpeg, "-y", "-i", str(mp4),
                    "-vf", "fps=12,scale=90*12:24*22:flags=lanczos",
                    str(gif)], capture_output=True, text=True, timeout=300)

    print(f"[render] {made} frames -> {mp4.name} ({mp4.stat().st_size//1024} KB)"
          f" and {gif.name} ({gif.stat().st_size//1024} KB)")


if __name__ == "__main__":
    main()
