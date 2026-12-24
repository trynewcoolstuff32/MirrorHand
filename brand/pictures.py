# SPDX-License-Identifier: FSL-1.1-MIT
"""Renders the pictures for GitHub from the drawing on the website, so that both always show the same: python brand/pictures.py
Needs Microsoft Edge, which opens without a window and loads nothing from the internet."""

import re
import shutil
import sys
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
BRAND, SITE = ROOT / "brand", ROOT / "website"
# One em is 10 points of the drawn iPhone. With a whole number of pixels for it, all lines are sharp.
README = """
body { background: none; }
.scene { inline-size: 1720px; margin: 0; }
.desk { --least: 28px; } .hold-button { font-size: 28px; } /* the README shows it at half its size */
"""
SOCIAL = """
.scene { inline-size: 1280px; margin: 0; }
.desk { --u: 9.5px; --least: 26px; --night: #3E74E0; block-size: 640px; border-radius: 0; background-size: auto, 1880px; background-position: 0 0; }
.desk > :not(.phone, .pointer, .words), .hold-button { display: none; }
.desk .phone { inset: 44px 88px auto auto; }
.desk .pointer { inset: calc(44px + 16.9em) calc(88px + 4.6em) auto auto; }
.words { position: absolute; inset: 0 auto 0 88px; display: flex; flex-direction: column; justify-content: center; color: #FFFFFF; font-size: 1px; }
.words .logo { inline-size: 292em; block-size: 50em; margin: 0 0 44em; padding: 0; stroke: none; fill: currentColor; }
.words b { font: 650 76em/1.04 var(--display); letter-spacing: -.035em; }
.words span { margin-block-start: 1em; font: 400 28em/1.4 var(--text); }
"""
WORDS = "<div class=\"words\">{logo}<b>Your iPhone<br>on your<br>Windows PC</b><span>For you, and for Claude and Codex</span></div>"
PICTURES = {
    "social.png": (SOCIAL, 1280, 640, False, WORDS),
    "readme.webp": (README, 1720, 1080, False, ""),  # as PNG, each of them would be ten times as large
    "readme-dark.webp": (README, 1720, 1080, True, ""),
}


def page(style, words):
    """The drawing alone, without the rest of the website."""
    html = (SITE / "index.html").read_text(encoding="utf-8")
    symbols = re.search(r'<svg class="sprite".*?</svg>\n', html, re.S)[0]
    desk = re.search(r'<div class="desk".*?</label>\n', html, re.S)[0]
    logo = (BRAND / "logo-mono.svg").read_text(encoding="utf-8").replace("<svg ", '<svg class="logo" ', 1)
    desk = desk.replace("\n", "\n" + words.format(logo=logo), 1)
    return (f'<!DOCTYPE html><html lang="en"><meta charset="utf-8"><base href="{SITE.as_uri()}/">'
            '<link rel="stylesheet" href="style.css"><link rel="stylesheet" href="scene.css">'
            f'<style>{style}</style>{symbols}<div class="scene">{desk}</div></html>')


def main(goal=BRAND, effort=6):  # effort: for the files as WebP. 6 takes most of a minute for each and makes the smallest ones
    sys.path.insert(0, str(ROOT / "tests"))
    from share_edge import Edge, Tab  # the browser of the tests
    edge = Edge()
    try:
        with tempfile.TemporaryDirectory() as folder:
            for name, (style, width, height, dark, words) in PICTURES.items():
                file = Path(folder) / f"{name}.html"
                file.write_text(page(style, words), encoding="utf-8")
                tab = Tab(edge, dark=dark, width=width, height=height)
                tab.call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=False)
                scheme = {"name": "prefers-color-scheme", "value": "dark" if dark else "light"}
                tab.call("Emulation.setEmulatedMedia", features=[scheme, {"name": "prefers-reduced-motion", "value": "reduce"}])
                tab.call("Emulation.setDefaultBackgroundColorOverride", color={"r": 0, "g": 0, "b": 0, "a": 0})
                tab.go(file.as_uri())
                tab.until("document.readyState === 'complete' && document.querySelector('.desk') !== null")
                shot = file.with_suffix(".png")
                tab.shot(shot)
                tab.close()
                if name.endswith(".png"):
                    shutil.copyfile(shot, goal / name)
                else:
                    with Image.open(shot) as picture:
                        picture.save(goal / name, quality=95, method=effort)
                print(f"{name}: {(goal / name).stat().st_size // 1000} KB")
        shutil.copyfile(BRAND / "social.png", SITE / "pictures/social.png")  # for whoever shares the address of the website
    finally:
        edge.close()


if __name__ == "__main__":
    main()
