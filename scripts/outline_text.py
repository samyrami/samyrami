#!/usr/bin/env python3
"""Turn every string on the cover into glyph outlines.

The cover is displayed through <img>, where web fonts cannot load, so its text
is drawn as paths. This script shapes each string with HarfBuzz (so kerning is
kept), extracts the outlines with fontTools and writes data/type.json, which
scripts/engrave.py reads. Run it again only when a cover string changes.

It is the one script here that needs third-party packages and the font files:

    python3 -m venv .venv
    .venv/bin/python -m pip install fonttools==4.69.1 uharfbuzz==0.57.0
    .venv/bin/python -I scripts/outline_text.py --fonts /path/to/inter-4.1

The font directory must hold Inter-Medium.ttf, Inter-SemiBold.ttf and
Inter-Bold.ttf from the Inter 4.1 release (extras/ttf). The fonts stay outside
this repository; only the outlines of the glyphs actually used are stored.
Inter is licensed under the SIL Open Font License 1.1.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
import tomllib

import uharfbuzz as hb
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.ttLib import TTFont

ROOT = pathlib.Path(__file__).resolve().parent.parent
INTER_VERSION = "4.1"
WEIGHTS = ("Medium", "SemiBold", "Bold")


def cover_strings(profile: dict) -> dict[str, tuple[str, str]]:
    """key -> (weight, text). scripts/engrave.py uses the same keys."""
    out: dict[str, tuple[str, str]] = {
        "name": ("Bold", profile["person"]["name"]),
        "role": ("Medium", profile["person"]["role"]),
        "location": ("SemiBold", profile["cover"]["location"]),
        "legend:question": ("Medium", profile["cover"]["legend_question"]),
        "legend:passages": ("Medium", profile["cover"]["legend_passages"]),
        "legend:answer": ("Medium", profile["cover"]["legend_answer"]),
    }
    for kind in sorted(profile["families"]):
        out[f"tag:{kind}"] = ("SemiBold", profile["families"][kind]["tag"])
    for i, stave in enumerate(profile["stave"]):
        out[f"label:{i}"] = ("Medium", stave["label"])
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--fonts", required=True, type=pathlib.Path, help="directory with the Inter 4.1 TTF files")
    args = ap.parse_args()

    profile = tomllib.loads((ROOT / "profile.toml").read_text(encoding="utf-8"))
    strings = cover_strings(profile)

    fonts = {}
    for weight in WEIGHTS:
        path = args.fonts / f"Inter-{weight}.ttf"
        if not path.is_file():
            sys.stderr.write(f"missing font file: Inter-{weight}.ttf\n")
            return 1
        blob = path.read_bytes()
        tt = TTFont(path)
        fonts[weight] = {
            "sha256": hashlib.sha256(blob).hexdigest(),
            "tt": tt,
            "glyph_set": tt.getGlyphSet(),
            "order": tt.getGlyphOrder(),
            "hb": hb.Font(hb.Face(blob)),
            "upem": tt["head"].unitsPerEm,
        }

    upems = sorted({f["upem"] for f in fonts.values()})
    if len(upems) != 1:
        sys.stderr.write("the font files disagree on unitsPerEm\n")
        return 1

    glyphs: dict[str, dict[str, str]] = {w: {} for w in WEIGHTS}
    runs: dict[str, dict] = {}
    for key in sorted(strings):
        weight, text = strings[key]
        font = fonts[weight]
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(font["hb"], buf, {"kern": True, "liga": True})
        x = 0
        run = []
        for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
            name = font["order"][info.codepoint]
            if name == ".notdef":
                sys.stderr.write(f"{key}: a character of {text!r} is not in Inter {weight}\n")
                return 1
            if name not in glyphs[weight]:
                pen = SVGPathPen(font["glyph_set"])
                font["glyph_set"][name].draw(pen)
                glyphs[weight][name] = pen.getCommands()
            if glyphs[weight][name]:  # spaces have no outline; keep only their advance
                # info.cluster is the character index, used for letter-spacing.
                run.append([name, x + pos.x_offset, pos.y_offset, info.cluster])
            x += pos.x_advance
        runs[key] = {"weight": weight, "text": text, "advance": x, "run": run}

    out = {
        "font": {
            "family": "Inter",
            "version": INTER_VERSION,
            "license": "SIL Open Font License 1.1",
            "files": {f"Inter-{w}.ttf": fonts[w]["sha256"] for w in WEIGHTS},
        },
        "units_per_em": upems[0],
        "glyphs": {w: dict(sorted(glyphs[w].items())) for w in WEIGHTS},
        "strings": runs,
    }
    target = ROOT / "data" / "type.json"
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    total = sum(len(g) for g in glyphs.values())
    print(f"wrote data/type.json: {len(runs)} strings, {total} glyph outlines, {target.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
