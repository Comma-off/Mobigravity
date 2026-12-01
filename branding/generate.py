#!/usr/bin/env python3
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Generate MobiGravity icon assets from one geometry definition.

Outputs (committed, so builds never need this script):
  branding/svg/                    SVG layers + composited previews
  branding/android/res/            VectorDrawable layers, adaptive icon XML, colors, splash theme
  branding/png/                    PNG previews (only if `rsvg-convert` is installed)

The artwork is original: an orb held above a tilted orbit, i.e. something lifted against
gravity. It shares only a general mood with Antigravity (soft gradients, a sense of lift);
no geometry or artwork from Google's icon is used.

Usage: python3 branding/generate.py
"""

from __future__ import annotations

import math
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent

# ---- palette ---------------------------------------------------------------
PALETTE = {
    "event_horizon": "#14173D",   # deep background
    "nebula": "#3E2FA8",          # background gradient end
    "orbit_cyan": "#38D3E6",
    "flare_magenta": "#E2559E",
    "lift_amber": "#FFB547",
    "moonlight": "#F5F2FF",       # light surfaces / light-variant background
    "orb_core": "#FFF4D6",
}

# ---- geometry (108 x 108 dp adaptive-icon canvas, safe zone r=33 around 54,54) ------
CX, CY = 54.0, 57.0          # orbit centre
RX, RY = 25.0, 9.0           # orbit radii
TILT = -20.0                 # degrees
STROKE = 5.0
ORB = (54.0, 51.0, 11.0)     # cx, cy, r
SAT_T = 35.0                 # satellite position on the orbit (degrees, front half)
SAT_R = 3.0


def _sat_local():
    t = math.radians(SAT_T)
    return RX * math.cos(t), RY * math.sin(t)


BACK = f"M {-RX:g},0 A {RX:g},{RY:g} 0 0 1 {RX:g},0"    # upper half: behind the orb
FRONT = f"M {RX:g},0 A {RX:g},{RY:g} 0 0 1 {-RX:g},0"   # lower half: in front of it


def _circle_path(cx, cy, r):
    return (f"M {cx - r:g},{cy:g} A {r:g},{r:g} 0 1 1 {cx + r:g},{cy:g} "
            f"A {r:g},{r:g} 0 1 1 {cx - r:g},{cy:g} Z")


# ---- SVG -------------------------------------------------------------------
def svg_background(light=False) -> str:
    a, b = (PALETTE["moonlight"], "#DCD6FF") if light else (PALETTE["event_horizon"], PALETTE["nebula"])
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 108 108" width="108" height="108">
  <defs><linearGradient id="bg" x1="0" y1="0" x2="108" y2="108" gradientUnits="userSpaceOnUse">
    <stop offset="0" stop-color="{a}"/><stop offset="1" stop-color="{b}"/></linearGradient></defs>
  <rect width="108" height="108" fill="url(#bg)"/>
</svg>
"""


def _fg_body(mono=False, light=False) -> str:
    sx, sy = _sat_local()
    ox, oy, r = ORB
    if mono:
        ring = 'stroke="#000"'
        orb = 'fill="#000"'
        sat = 'fill="#000"'
        defs = ""
    else:
        ring = 'stroke="url(#ring)"'
        orb = 'fill="url(#orb)"'
        sat = f'fill="{PALETTE["orbit_cyan"] if not light else PALETTE["nebula"]}"'
        defs = f"""<defs>
    <linearGradient id="ring" x1="{-RX:g}" y1="0" x2="{RX:g}" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="{PALETTE['orbit_cyan']}"/>
      <stop offset="0.55" stop-color="{PALETTE['flare_magenta']}"/>
      <stop offset="1" stop-color="{PALETTE['lift_amber']}"/></linearGradient>
    <radialGradient id="orb" cx="{ox - 4:g}" cy="{oy - 5:g}" r="{r * 1.5:g}" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="{PALETTE['orb_core']}"/>
      <stop offset="0.6" stop-color="{PALETTE['lift_amber']}"/>
      <stop offset="1" stop-color="{PALETTE['flare_magenta']}"/></radialGradient>
  </defs>"""
    g = f'transform="translate({CX:g},{CY:g}) rotate({TILT:g})"'
    return f"""{defs}
  <g {g}><path d="{BACK}" fill="none" {ring} stroke-width="{STROKE:g}" stroke-linecap="round"/></g>
  <circle cx="{ox:g}" cy="{oy:g}" r="{r:g}" {orb}/>
  <g {g}><path d="{FRONT}" fill="none" {ring} stroke-width="{STROKE:g}" stroke-linecap="round"/>
    {'' if mono else f'<circle cx="{sx:.2f}" cy="{sy:.2f}" r="{SAT_R:g}" {sat}/>'}</g>"""


def svg_foreground(mono=False, light=False) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 108 108" width="108" height="108">'
            f'{_fg_body(mono, light)}\n</svg>\n')


def svg_composite(mask="circle", light=False, themed=False, size=432) -> str:
    """Launcher-style preview: background + foreground, clipped to a mask, zoomed to the
    72dp visible area the way launchers show adaptive icons."""
    clip = ('<circle cx="54" cy="54" r="36"/>' if mask == "circle"
            else '<rect x="18" y="18" width="72" height="72" rx="20"/>')
    if themed:
        bg = '<rect width="108" height="108" fill="#E8E2FF"/>'
        fg = _fg_body(mono=True).replace('"#000"', '"#2E2670"')
    else:
        bg = svg_background(light).split("\n", 1)[1].rsplit("</svg>", 1)[0]
        fg = _fg_body(light=light)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="18 18 72 72" width="{size}" height="{size}">
  <defs><clipPath id="m">{clip}</clipPath></defs>
  <g clip-path="url(#m)">{bg}{fg}</g>
</svg>
"""


# ---- Android VectorDrawable ------------------------------------------------
def _vd(body: str) -> str:
    return f"""<?xml version="1.0" encoding="utf-8"?>
<!-- Generated by branding/generate.py. Do not edit by hand. -->
<vector xmlns:android="http://schemas.android.com/apk/res/android"
    xmlns:aapt="http://schemas.android.com/aapt"
    android:width="108dp" android:height="108dp"
    android:viewportWidth="108" android:viewportHeight="108">
{body}</vector>
"""


def _vd_grad_linear(x1, y1, x2, y2, stops):
    s = "".join(f'\n                <item android:offset="{o}" android:color="{c}"/>' for o, c in stops)
    return (f'<gradient android:type="linear" android:startX="{x1:g}" android:startY="{y1:g}" '
            f'android:endX="{x2:g}" android:endY="{y2:g}">{s}\n            </gradient>')


def vd_background(light=False) -> str:
    a, b = (PALETTE["moonlight"], "#DCD6FF") if light else (PALETTE["event_horizon"], PALETTE["nebula"])
    return _vd(f"""    <path android:pathData="M0,0h108v108h-108z">
        <aapt:attr name="android:fillColor">
            {_vd_grad_linear(0, 0, 108, 108, [(0, a), (1, b)])}
        </aapt:attr>
    </path>
""")


def vd_foreground(mono=False) -> str:
    sx, sy = _sat_local()
    ox, oy, r = ORB
    if mono:
        ring = 'android:strokeColor="#FF000000"'
        orb = 'android:fillColor="#FF000000"'
        sat = orb
    else:
        grad = _vd_grad_linear(-RX, 0, RX, 0, [(0, PALETTE["orbit_cyan"]), (0.55, PALETTE["flare_magenta"]),
                                               (1, PALETTE["lift_amber"])])
        ring = f'>\n            <aapt:attr name="android:strokeColor">\n                {grad}\n            </aapt:attr'
        orb_grad = "".join(f'\n                <item android:offset="{o}" android:color="{c}"/>' for o, c in
                           [(0, PALETTE["orb_core"]), (0.6, PALETTE["lift_amber"]), (1, PALETTE["flare_magenta"])])
        orb = (f'>\n        <aapt:attr name="android:fillColor">\n            <gradient android:type="radial" '
               f'android:centerX="{ox - 4:g}" android:centerY="{oy - 5:g}" android:gradientRadius="{r * 1.5:g}">'
               f'{orb_grad}\n            </gradient>\n        </aapt:attr')
        sat = f'android:fillColor="{PALETTE["orbit_cyan"]}"'

    def ring_path(d):
        attrs = (f'android:pathData="{d}" android:strokeWidth="{STROKE:g}" '
                 f'android:strokeLineCap="round" android:fillColor="#00000000"')
        if mono:
            return f"        <path {attrs} {ring}/>\n"
        return f"        <path {attrs}{ring}>\n        </path>\n"

    grp = f'android:translateX="{CX:g}" android:translateY="{CY:g}" android:rotation="{TILT:g}"'
    orb_el = (f'    <path android:pathData="{_circle_path(ox, oy, r)}" {orb}/>\n' if mono
              else f'    <path android:pathData="{_circle_path(ox, oy, r)}"{orb}>\n    </path>\n')
    return _vd(f"""    <group {grp}>
{ring_path(BACK)}    </group>
{orb_el}    <group {grp}>
{ring_path(FRONT)}{'' if mono else f'        <path android:pathData="{_circle_path(sx, sy, SAT_R)}" {sat}/>' + chr(10)}    </group>
""")


ADAPTIVE = """<?xml version="1.0" encoding="utf-8"?>
<!-- Generated by branding/generate.py. Do not edit by hand. -->
<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
    <background android:drawable="@drawable/mobigravity_ic_background"/>
    <foreground android:drawable="@drawable/mobigravity_ic_foreground"/>
    <monochrome android:drawable="@drawable/mobigravity_ic_monochrome"/>
</adaptive-icon>
"""


def colors_xml(night=False) -> str:
    items = "\n".join(f'    <color name="mobigravity_{k}">{v}</color>' for k, v in PALETTE.items())
    bg = PALETTE["event_horizon"] if night else PALETTE["moonlight"]
    return f"""<?xml version="1.0" encoding="utf-8"?>
<!-- Generated by branding/generate.py. Do not edit by hand. -->
<resources>
{items}
    <color name="mobigravity_splash_background">{bg}</color>
</resources>
"""


SPLASH = """<?xml version="1.0" encoding="utf-8"?>
<!-- Generated by branding/generate.py. Do not edit by hand.
     Android 12+ SplashScreen attributes; applied by the planned theme patch. -->
<resources>
    <style name="MobiGravity.Splash" parent="@android:style/Theme.DeviceDefault.NoActionBar">
        <item name="android:windowSplashScreenBackground">@color/mobigravity_splash_background</item>
        <item name="android:windowSplashScreenAnimatedIcon">@drawable/mobigravity_ic_foreground</item>
    </style>
</resources>
"""


def main() -> None:
    svg = HERE / "svg"
    res = HERE / "android" / "res"
    for d in (svg, res / "drawable", res / "drawable-night", res / "mipmap-anydpi-v26",
              res / "values", res / "values-night", res / "values-v31"):
        d.mkdir(parents=True, exist_ok=True)

    files = {
        svg / "background.svg": svg_background(),
        svg / "background-light.svg": svg_background(light=True),
        svg / "foreground.svg": svg_foreground(),
        svg / "foreground-light.svg": svg_foreground(light=True),
        svg / "monochrome.svg": svg_foreground(mono=True),
        svg / "preview-circle.svg": svg_composite("circle"),
        svg / "preview-squircle.svg": svg_composite("squircle"),
        svg / "preview-light.svg": svg_composite("squircle", light=True),
        svg / "preview-themed.svg": svg_composite("circle", themed=True),
        res / "drawable" / "mobigravity_ic_background.xml": vd_background(),
        res / "drawable-night" / "mobigravity_ic_background.xml": vd_background(),
        res / "drawable" / "mobigravity_ic_foreground.xml": vd_foreground(),
        res / "drawable" / "mobigravity_ic_monochrome.xml": vd_foreground(mono=True),
        res / "mipmap-anydpi-v26" / "mobigravity_ic_launcher.xml": ADAPTIVE,
        res / "values" / "mobigravity_colors.xml": colors_xml(),
        res / "values-night" / "mobigravity_colors.xml": colors_xml(night=True),
        res / "values-v31" / "mobigravity_splash.xml": SPLASH,
    }
    # The launcher icon keeps the dark background in both themes (it is the brand mark);
    # the light background variant is used for in-app surfaces and store graphics.
    for p, text in files.items():
        p.write_text(text)

    rsvg = shutil.which("rsvg-convert")
    if rsvg:
        png = HERE / "png"
        png.mkdir(exist_ok=True)
        for name in ("preview-circle", "preview-squircle", "preview-light", "preview-themed"):
            for size in (48, 192, 512):
                subprocess.run([rsvg, "-w", str(size), "-h", str(size), str(svg / f"{name}.svg"),
                                "-o", str(png / f"{name}-{size}.png")], check=True)
    print(f"wrote {len(files)} files" + (" and PNG previews" if rsvg else ""))


if __name__ == "__main__":
    main()
