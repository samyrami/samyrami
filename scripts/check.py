#!/usr/bin/env python3
"""Checks that keep the profile honest and unbroken.

    python3 scripts/check.py           everything that needs no network
    python3 scripts/check.py --links   also: is every linked page still there?

Standard library only. Exits non-zero and lists every problem found.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import build      # noqa: E402
import engrave    # noqa: E402

ROOT = build.ROOT
SVG_NS = "{http://www.w3.org/2000/svg}"
COVERS = {"dark": "assets/partitura-dark.svg", "light": "assets/partitura-light.svg"}
MAX_SVG_BYTES = 150_000
MAX_ANIMATED = 110
SKIP_DIRS = {".git", ".venv", "preview", "__pycache__", ".claude"}
FORBIDDEN_TAGS = {"script", "foreignObject", "image", "iframe", "animate", "animateTransform",
                  "animateMotion", "set", "audio", "video", "a"}
HEX = re.compile(r"#[0-9A-Fa-f]{6}\b")
URL = re.compile(r"https?://[^\s\"'<>)`\]]+")
EMAIL = re.compile(r"[A-Za-z0-9._%+\-\[\]]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")
NOREPLY = re.compile(r"@users\.noreply\.github\.com$", re.IGNORECASE)

problems: list[str] = []


def fail(message: str) -> None:
    problems.append(message)


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


# ---- the cover ----------------------------------------------------------------
def check_cover(theme: str, path: str, profile: dict) -> str:
    text = read(path)
    if len(text.encode("utf-8")) > MAX_SVG_BYTES:
        fail(f"{path}: larger than {MAX_SVG_BYTES} bytes")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as err:
        fail(f"{path}: not well-formed XML ({err})")
        return text
    if root.tag != SVG_NS + "svg" or not root.get("viewBox") or root.get("role") != "img":
        fail(f"{path}: the root must be <svg> with a viewBox and role=\"img\"")

    animated = 0
    for el in root.iter():
        tag = el.tag.replace(SVG_NS, "")
        if tag in FORBIDDEN_TAGS:
            fail(f"{path}: <{tag}> is not allowed in the cover")
        for name, value in el.attrib.items():
            local = name.split("}")[-1]
            if local.startswith("on"):
                fail(f"{path}: event attribute {local}")
            if local == "href" and not value.startswith("#"):
                fail(f"{path}: href must point inside the file, found {value[:40]}")
        if set((el.get("class") or "").split()) & {"m", "h", "s", "o"}:
            animated += 1
    if animated > MAX_ANIMATED:
        fail(f"{path}: {animated} animated nodes, the limit is {MAX_ANIMATED}")

    style = "".join(el.text or "" for el in root.iter(SVG_NS + "style"))
    if "prefers-reduced-motion" not in style:
        fail(f"{path}: the cover must stop under prefers-reduced-motion")
    if "@import" in text or re.search(r"url\((?!#)", text):
        fail(f"{path}: external resource reference")

    title, desc = root.find(SVG_NS + "title"), root.find(SVG_NS + "desc")
    if title is None or desc is None or (desc.text or "") != profile["cover"]["alt"]:
        fail(f"{path}: <title> and <desc> must exist and <desc> must be the alt text from profile.toml")

    # Marks stay on the canvas and inside the score. Rectangles inside a moved
    # group (the playhead) are in that group's own coordinates, so skip them.
    moved = {child for parent in root.iter() if parent.get("transform") for child in parent.iter()}
    for el in root.iter(SVG_NS + "rect"):
        if el in moved:
            continue
        x, w = float(el.get("x", 0)), float(el.get("width", 0))
        if x < 0 or x + w > engrave.W:
            fail(f"{path}: a rectangle leaves the canvas (x={x})")
    defs = root.find(SVG_NS + "defs")
    for group in defs.iter(SVG_NS + "g") if defs is not None else ():
        for el in group.iter(SVG_NS + "rect"):
            x, w = float(el.get("x", 0)), float(el.get("width", 0))
            if x < engrave.X0 - 2 or x + w > engrave.X1 + 2:
                fail(f"{path}: a mark lies outside the staves (x={x})")

    # The staves on the cover are the staves in profile.toml, in order.
    drawn = [(el.get("data-kind"), el.get("data-label")) for el in root.iter(SVG_NS + "g") if el.get("data-stave")]
    wanted = [(s["kind"], s["label"]) for s in profile["stave"]]
    if drawn != wanted:
        fail(f"{path}: staves on the cover differ from profile.toml")

    # Regenerating must reproduce the file exactly.
    fresh, _ = engrave.engrave(theme)
    if fresh != text:
        fail(f"{path}: out of date, run python3 scripts/engrave.py")
    return text


def check_type_fits() -> None:
    """Text on the cover is outlines, so its width is known exactly."""
    type_data = json.loads(read("data/type.json"))
    t = engrave.Type(type_data)
    right = engrave.W - engrave.MARGIN
    limits = [("name", 46, 0.0, engrave.MARGIN, right - 190),
              ("role", 15.5, 0.0, engrave.MARGIN + 1, right)]
    for key in type_data["strings"]:
        if key.startswith("label:"):
            limits.append((key, 14, 0.0, engrave.MARGIN + 72, engrave.X0 - 18))
        if key.startswith("tag:"):
            limits.append((key, 13, 0.08, engrave.MARGIN, engrave.MARGIN + 66))
    for key, size, tracking, x, limit in limits:
        if x + t.width(key, size, tracking) > limit:
            fail(f"data/type.json: '{type_data['strings'][key]['text']}' is too long for its place on the cover")


def check_pair(dark: str, light: str) -> None:
    if HEX.sub("#", dark) != HEX.sub("#", light):
        fail("assets: the dark and light covers differ in more than colour")


# ---- the text -----------------------------------------------------------------
def check_generated(profile: dict) -> None:
    for name, fresh in (("README.md", build.readme(profile)), ("llms.txt", build.llms(profile))):
        if read(name) != fresh:
            fail(f"{name}: out of date, run python3 scripts/build.py")


def check_readme_markup(profile: dict) -> None:
    text = read("README.md")
    for bad in ("style=", "class=", "<svg", "<style", "<script", "<iframe", "<table"):
        if bad in text:
            fail(f"README.md: contains {bad}, which GitHub strips or which breaks on a phone")
    if text.count('<source media="(prefers-color-scheme: dark)"') != text.count("<source"):
        fail('README.md: every <source> must use exactly media="(prefers-color-scheme: dark)"')
    for src in re.findall(r'(?:src|srcset)="([^"]+)"', text):
        if not src.startswith("./assets/") or not (ROOT / src).is_file():
            fail(f"README.md: image {src} must be a file under ./assets/")
    if f'alt="{profile["cover"]["alt"]}"' not in text:
        fail("README.md: the cover's alt text must be the one in profile.toml")
    if re.search(r"<img(?![^>]*\balt=)", text):
        fail("README.md: an image has no alt text")
    if len(text.encode("utf-8")) > 20_000:
        fail("README.md: longer than 20 KB")


def check_whitelist(profile: dict) -> None:
    allowed = set(build.allowed_urls(profile))
    user = profile["person"]["github"]
    repos = {user} | set(build.public_repos(profile))
    for name in ("README.md", "llms.txt", "AGENTS.md", *COVERS.values()):
        text = read(name)
        for url in URL.findall(text):
            url = url.rstrip(".,;:")
            if url == "http://www.w3.org/2000/svg":
                continue
            if url not in allowed:
                fail(f"{name}: {url} is not listed in profile.toml")
        for owner, repo in re.findall(r"github(?:usercontent)?\.com/([\w.\-]+)/([\w.\-]+)", text):
            repo = repo.rstrip(".")
            if owner != user or repo not in repos:
                fail(f"{name}: repository {owner}/{repo} is not listed in profile.toml")


def check_no_email() -> None:
    for path in sorted(ROOT.rglob("*")):
        rel = path.relative_to(ROOT)
        if any(part in SKIP_DIRS for part in rel.parts) or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            fail(f"{rel}: not a UTF-8 text file")
            continue
        for number, line in enumerate(text.splitlines(), 1):
            for match in EMAIL.finditer(line):
                if not NOREPLY.search(match.group(0)):
                    fail(f"{rel}:{number}: contains an e-mail address")


# ---- the links (network) --------------------------------------------------------
def fetch(url: str, token: str | None = None) -> tuple[int, bytes]:
    headers = {"User-Agent": "profile-link-check", "Accept": "application/vnd.github+json, text/html, */*"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as res:
            return res.status, res.read()
    except urllib.error.HTTPError as err:
        return err.code, b""
    except (urllib.error.URLError, TimeoutError) as err:
        fail(f"{url}: unreachable ({err})")
        return 0, b""


def check_links(profile: dict) -> None:
    status, _ = fetch(profile["links"]["portfolio"])
    if status != 200:
        fail(f"portfolio: answered {status}")
    # LinkedIn refuses automated requests, so it is not checked here.
    token = os.environ.get("GITHUB_TOKEN") or None
    user = profile["person"]["github"]
    for repo in build.public_repos(profile):
        status, body = fetch(f"https://api.github.com/repos/{user}/{repo}", token)
        if status != 200:
            fail(f"{user}/{repo}: the API answered {status}; it may have been renamed, removed or made private")
        elif json.loads(body).get("private"):
            fail(f"{user}/{repo}: is private, so its link on the profile is dead for visitors")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--links", action="store_true", help="also check, over the network, that linked pages exist")
    args = ap.parse_args()

    profile = build.load()
    covers = {theme: check_cover(theme, path, profile) for theme, path in COVERS.items()}
    check_pair(covers["dark"], covers["light"])
    check_type_fits()
    check_generated(profile)
    check_readme_markup(profile)
    check_whitelist(profile)
    check_no_email()
    if args.links:
        check_links(profile)

    if problems:
        print(f"{len(problems)} problem(s):")
        for p in problems:
            print(f"  - {p}")
        return 1
    print("check: ok" + (" (with links)" if args.links else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
