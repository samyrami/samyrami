#!/usr/bin/env python3
"""Engrave the cover: a looping score in which each stave is an assistant.

Reads profile.toml (what the staves are) and data/type.json (glyph outlines)
and writes assets/partitura-dark.svg and assets/partitura-light.svg.

    python3 scripts/engrave.py                 write both covers
    python3 scripts/engrave.py --freeze 3.5    stills at t = 3.5 s, into preview/

Standard library only. The output is deterministic: integer pseudo-random
numbers, no trigonometry, every number printed with fixed decimals, so the
same inputs give the same bytes on any machine.

How the animation is built, because the constraints are unusual:
  * The file is shown through <img>, so there is no script, no web font and no
    interaction. Everything is CSS @keyframes in one <style>.
  * Only opacity and one translateX are animated. Each group of marks has a
    "lit" copy on top of it whose opacity pulses when the playhead reaches it.
  * Every animated node starts mid-cycle (negative animation-delay) and its
    state at t = 0 is also written into its plain attributes. A browser that
    does not animate, or a visitor who prefers reduced motion, therefore sees
    exactly the first frame: a complete score caught mid-performance.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import tomllib

ROOT = pathlib.Path(__file__).resolve().parent.parent

# ---- canvas -----------------------------------------------------------------
W, H = 960, 432
MARGIN = 40
X0, X1 = 348, 892            # the playhead sweeps between these
STAVE_Y0, STAVE_PITCH = 170, 31
MEASURES = 8
CHUNK = 36                   # marks are lit in groups this wide
SQUARES, SQUARE_PITCH = 8, 10.5

# ---- time -------------------------------------------------------------------
LOOP = 12.0                  # seconds
SWEEP = 9.6                  # seconds the playhead takes to cross
PHASE0 = 0.58 * SWEEP        # where the performance is at t = 0

# ---- the music --------------------------------------------------------------
# One row per stave: (kind, start, length[, lit squares]) in units from X0.
# q = question, p = retrieved passages, a = answer. A "p" segment is only
# allowed on a stave whose repository really has a vector store.
SCORE = [
    [("q", 0, 88), ("a", 100, 216), ("q", 366, 82), ("a", 460, 84)],
    [("a", 0, 60), ("q", 96, 76), ("p", 184, 84, (1, 4, 6)), ("a", 280, 232)],
    [("q", 40, 104), ("a", 156, 180), ("q", 400, 96), ("a", 508, 36)],
    [("a", 0, 112), ("q", 150, 84), ("p", 246, 84, (0, 3, 7)), ("a", 342, 196)],
    [("q", 14, 96), ("p", 122, 84, (2, 5, 6)), ("a", 218, 170), ("q", 440, 92)],
    [("a", 0, 168), ("q", 208, 70), ("p", 290, 84, (1, 2, 6)), ("a", 386, 150)],
]

# ---- colour -----------------------------------------------------------------
# The two covers are the same drawing with these values swapped; nothing else
# may differ between the files.
PALETTES = {
    "dark": {
        "paper": "#020817", "edge": "#1E293B",
        "name0": "#3B82F6", "name1": "#60A5FA",
        "text": "#94A3B8", "label": "#CBD5E1", "tag": "#60A5FA",
        "line": "#1E293B", "bar": "#172033", "frame": "#475569",
        "q": "#64748B", "q_lit": "#F1F5F9",
        "a": "#2563EB", "a_lit": "#93C5FD",
        "idle": "#334155", "idle_lit": "#7C8BA1",
        "hit": "#60A5FA", "hit_lit": "#FFFFFF",
        "mute": "#1B2638", "mute_text": "#64748B", "mute_tag": "#475569",
        "head": "#60A5FA", "bead": "#F8FAFC", "bead_edge": "#020817",
    },
    "light": {
        "paper": "#F8FAFC", "edge": "#E2E8F0",
        "name0": "#1D4ED8", "name1": "#2563EB",
        "text": "#475569", "label": "#1E293B", "tag": "#1D4ED8",
        "line": "#CBD5E1", "bar": "#E8EDF3", "frame": "#475569",
        "q": "#94A3B8", "q_lit": "#0F172A",
        "a": "#3B82F6", "a_lit": "#1E3A8A",
        "idle": "#CBD5E1", "idle_lit": "#64748B",
        "hit": "#2563EB", "hit_lit": "#0F172A",
        "mute": "#E2E8F0", "mute_text": "#64748B", "mute_tag": "#94A3B8",
        "head": "#2563EB", "bead": "#1D4ED8", "bead_edge": "#F8FAFC",
    },
}
FLAG = ("#FCD116", "#003893", "#CE1126")   # the one non-blue accent, same in both


def n(x: float) -> str:
    """A number with at most two decimals, printed the same everywhere."""
    s = f"{x:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def secs(x: float) -> str:
    return f"{x:.3f}s"


class Rng:
    """A 64-bit linear congruential generator: integer maths, so reproducible."""

    def __init__(self, seed: int) -> None:
        self.state = (seed * 2654435761 + 1013904223) % (1 << 64)

    def random(self) -> float:
        self.state = (self.state * 6364136223846793005 + 1442695040888963407) % (1 << 64)
        return (self.state >> 32) / (1 << 32)

    def uniform(self, lo: float, hi: float) -> float:
        return lo + (hi - lo) * self.random()


# ---- timing -----------------------------------------------------------------
def pulse(tau: float, attack: float, hold: float, fade: float) -> float:
    """Opacity of a lit overlay `tau` seconds after the playhead reached it."""
    if tau < attack:
        return tau / attack
    if tau < hold:
        return 1.0
    if tau < fade:
        return 1.0 - (tau - hold) / (fade - hold)
    return 0.0


MARK = (0.12, 0.30, 1.80)    # attack, end of hold, end of fade, in seconds
HIT = (0.12, 0.72, 3.60)


def keyframes(name: str, shape: tuple[float, float, float]) -> str:
    a, h, f = (100 * v / LOOP for v in shape)
    return (f"@keyframes {name}{{0%{{opacity:0}}{n(a)}%{{opacity:1}}{n(h)}%{{opacity:1}}"
            f"{n(f)}%{{opacity:0}}100%{{opacity:0}}}}")


# ---- type -------------------------------------------------------------------
class Type:
    def __init__(self, data: dict) -> None:
        self.data = data
        self.upem = data["units_per_em"]
        self.ids: dict[tuple[str, str], str] = {}
        for weight in sorted(data["glyphs"]):
            for name in sorted(data["glyphs"][weight]):
                if data["glyphs"][weight][name]:
                    self.ids[(weight, name)] = f"g{len(self.ids)}"
        self.used: list[tuple[str, str]] = []

    def width(self, key: str, size: float, tracking: float = 0.0) -> float:
        s = self.data["strings"][key]
        return (s["advance"] + tracking * self.upem * (len(s["text"]) - 1)) * size / self.upem

    def draw(self, key: str, x: float, y: float, size: float, fill: str,
             anchor: str = "start", tracking: float = 0.0) -> str:
        s = self.data["strings"][key]
        if anchor == "end":
            x -= self.width(key, size, tracking)
        scale = size / self.upem
        uses = []
        for name, gx, gy, cluster in s["run"]:
            ref = (s["weight"], name)
            if ref not in self.used:
                self.used.append(ref)
            gx = gx + tracking * self.upem * cluster
            y_attr = f' y="{n(gy)}"' if gy else ""
            uses.append(f'<use href="#{self.ids[ref]}" x="{n(gx)}"{y_attr}/>')
        return (f'<g transform="translate({n(x)} {n(y)}) scale({scale:.5f} -{scale:.5f})" '
                f'fill="{fill}">{"".join(uses)}</g>')

    def defs(self) -> str:
        return "".join(f'<path id="{self.ids[ref]}" d="{self.data["glyphs"][ref[0]][ref[1]]}"/>'
                       for ref in sorted(self.used, key=lambda r: int(self.ids[r][1:])))


# ---- marks ------------------------------------------------------------------
def rect(x: float, y: float, w: float, h: float, r: float = 1.5) -> str:
    return f'<rect x="{n(x)}" y="{n(y)}" width="{n(w)}" height="{n(h)}" rx="{n(r)}"/>'


def voice_marks(rng: Rng, x: float, y: float, length: float) -> list[tuple[float, str]]:
    """A run of speech: bars centred on the stave line, like a waveform."""
    pitch, width = 6.5, 3.0
    count = int((length + pitch - width) / pitch)
    ctrl = [rng.uniform(0.25, 1.0) for _ in range(count // 4 + 2)]
    out = []
    for i in range(count):
        k, frac = i // 4, (i % 4) / 4
        env = ctrl[k] * (1 - frac) + ctrl[k + 1] * frac
        height = 4 + 18 * env * rng.uniform(0.55, 1.0)
        if rng.random() < 0.09:       # a breath
            height = 4
        bx = x + i * pitch
        out.append((bx, rect(bx, y - height / 2, width, height)))
    return out


def text_marks(rng: Rng, x: float, y: float, length: float) -> list[tuple[float, str]]:
    """A run of writing: two lines of words, the second a little shorter."""
    out = []
    for row, dy in enumerate((-4.5, 4.5)):
        limit = length if row == 0 else length * rng.uniform(0.72, 0.92)
        cx = 0.0
        while True:
            word = rng.uniform(7, 24)
            if cx + word > limit:
                rest = limit - cx
                if rest >= 6:
                    out.append((x + cx, rect(x + cx, y + dy - 1.5, rest, 3)))
                break
            out.append((x + cx, rect(x + cx, y + dy - 1.5, word, 3)))
            cx += word + 4.5
    return out


def square(x: float, y: float, size: float) -> str:
    return rect(x - size / 2, y - size / 2, size, size, 1.6)


class Cover:
    def __init__(self, profile: dict, type_data: dict, theme: str, freeze: float | None) -> None:
        self.p = profile
        self.c = PALETTES[theme]
        self.type = Type(type_data)
        self.frozen = freeze is not None
        self.phase = (PHASE0 + (freeze or 0.0)) % LOOP
        self.speed = (X1 - X0) / SWEEP
        self.defs: list[str] = []
        self.animated = 0
        staves = profile["stave"]
        self.active = [s for s in staves if not s.get("private")]
        if len(self.active) != len(SCORE) or len(staves) != len(SCORE) + 1 or not staves[-1].get("private"):
            raise SystemExit(f"the score is engraved for {len(SCORE)} staves followed by one private stave")
        self.ys = [STAVE_Y0 + i * STAVE_PITCH for i in range(len(staves))]
        self.top, self.bottom = self.ys[0] - 14, self.ys[-1] + 14

    # -- animation helpers --
    def lit(self, ref: str, cls: str, anim: str, x: float, shape) -> str:
        """The lit copy of a group of marks, pulsing when the playhead reaches x."""
        tau = (self.phase - (x - X0) / self.speed) % LOOP
        opacity = pulse(tau, *shape)
        self.animated += 1
        if self.frozen:
            return f'<use href="#{ref}" class="{cls}" opacity="{n(opacity)}"/>'
        return (f'<use href="#{ref}" class="{cls} {anim}" opacity="{n(opacity)}" '
                f'style="animation-delay:-{secs(tau)}"/>')

    def group(self, marks: list[str]) -> str:
        ref = f"k{len(self.defs)}"
        self.defs.append(f'<g id="{ref}">{"".join(marks)}</g>')
        return ref

    # -- parts --
    def title_block(self) -> str:
        c, t = self.c, self.type
        right = W - MARGIN
        return "".join((
            t.draw("name", MARGIN, 86, 46, "url(#ng)"),
            t.draw("role", MARGIN + 1, 116, 15.5, c["text"]),
            t.draw("location", right, 56, 13, c["text"], anchor="end", tracking=0.12),
            f'<rect x="{right - 36}" y="66" width="36" height="4" fill="{FLAG[0]}"/>',
            f'<rect x="{right - 36}" y="70" width="36" height="2" fill="{FLAG[1]}"/>',
            f'<rect x="{right - 36}" y="72" width="36" height="2" fill="{FLAG[2]}"/>',
        ))

    def frame(self) -> str:
        c = self.c
        out = []
        for k in range(1, MEASURES):
            x = X0 + k * (X1 - X0) / MEASURES
            out.append(f'<path d="M{n(x)} {self.top}V{self.bottom}" stroke="{c["bar"]}"/>')
        out.append(f'<path d="M{X0} {self.top}V{self.bottom}" stroke="{c["frame"]}" stroke-width="1.5"/>')
        out.append(f'<path d="M{X0 - 6} {self.top - 5}H{X0 - 12}V{self.bottom + 5}H{X0 - 6}" '
                   f'fill="none" stroke="{c["frame"]}" stroke-width="2"/>')
        # End-repeat sign: a pair of dots on every written stave, then thin and thick barlines.
        for y in self.ys[:-1]:
            for dy in (-5.5, 5.5):
                out.append(f'<circle cx="{X1 + 8}" cy="{n(y + dy)}" r="1.9" fill="{c["frame"]}"/>')
        out.append(f'<rect x="{X1 + 14}" y="{self.top}" width="1.5" height="{self.bottom - self.top}" fill="{c["frame"]}"/>')
        out.append(f'<rect x="{X1 + 19}" y="{self.top}" width="5" height="{self.bottom - self.top}" fill="{c["frame"]}"/>')
        return "".join(out)

    def stave(self, index: int) -> str:
        c, t = self.c, self.type
        stave = self.p["stave"][index]
        y = self.ys[index]
        tag = t.draw(f"tag:{stave['kind']}", MARGIN, y + 4.6, 13, c["tag"], tracking=0.08)
        label = t.draw(f"label:{index}", MARGIN + 72, y + 4.8, 14, c["label"])
        out = [f'<path d="M{X0} {y}H{X1}" stroke="{c["line"]}"/>', tag, label]
        rng = Rng(101 + index * 7919)
        for seg in SCORE[index]:
            kind, start, length = seg[0], seg[1], seg[2]
            x = X0 + start
            if kind == "p":
                if not stave.get("retrieval"):
                    raise SystemExit(f"stave {index + 1} has retrieved passages in the score but retrieval = false")
                out.append(self.passages(x, y, seg[3]))
                continue
            marks = voice_marks(rng, x, y, length) if stave["kind"] == "voice" else text_marks(rng, x, y, length)
            chunks: dict[int, list[str]] = {}
            for mx, markup in marks:
                chunks.setdefault(int((mx - x) // CHUNK), []).append(markup)
            for k in sorted(chunks):
                ref = self.group(chunks[k])
                out.append(f'<use href="#{ref}" class="{kind}"/>')
                out.append(self.lit(ref, kind.upper(), "m", x + k * CHUNK, MARK))
        return (f'<g data-stave="{index + 1}" data-kind="{stave["kind"]}" data-label="{stave["label"]}">'
                f'{"".join(out)}</g>')

    def passages(self, x: float, y: float, hits: tuple[int, ...]) -> str:
        """Documents looked up: a row of squares, a few of which are the passages used."""
        out = []
        half = SQUARES // 2
        for part in (range(0, half), range(half, SQUARES)):
            idle = [square(x + 3.5 + i * SQUARE_PITCH, y, 7) for i in part if i not in hits]
            if idle:
                ref = self.group(idle)
                out.append(f'<use href="#{ref}" class="i"/>')
                out.append(self.lit(ref, "I", "m", x + part[0] * SQUARE_PITCH, MARK))
        for i in hits:
            ref = self.group([square(x + 3.5 + i * SQUARE_PITCH, y, 8.6)])
            out.append(f'<use href="#{ref}" class="x"/>')
            out.append(self.lit(ref, "X", "h", x + i * SQUARE_PITCH, HIT))
        return "".join(out)

    def private_stave(self) -> str:
        """Private work: present in the score, but not written out."""
        c, t = self.c, self.type
        index = len(self.ys) - 1
        stave = self.p["stave"][index]
        y = self.ys[index]
        rng = Rng(977)
        marks = []
        x = 6.0
        while x < X1 - X0 - 40:
            length = rng.uniform(30, 86)
            marks += [m for _, m in text_marks(rng, X0 + x, y, length)]
            x += length + rng.uniform(16, 44)
        return (f'<g data-stave="{index + 1}" data-kind="{stave["kind"]}" data-label="{stave["label"]}">'
                f'<path d="M{X0} {y}H{X1}" stroke="{c["line"]}" stroke-dasharray="2 5"/>'
                + t.draw(f"tag:{stave['kind']}", MARGIN, y + 4.6, 13, c["mute_tag"], tracking=0.08)
                + t.draw(f"label:{index}", MARGIN + 72, y + 4.8, 14, c["mute_text"])
                + f'<g fill="{c["mute"]}">{"".join(marks)}</g></g>')

    def playhead(self) -> str:
        c = self.c
        ph = self.phase
        on_stage = ph <= SWEEP
        x = X0 + (X1 - X0) * (ph / SWEEP if on_stage else 1.0)
        fade = SWEEP * 0.03
        opacity = 0.0
        if on_stage:
            opacity = min(1.0, ph / fade, (SWEEP - ph) / fade)
        beads = "".join(f'<circle cy="{y}" r="2.7" fill="{c["bead"]}" stroke="{c["bead_edge"]}"/>'
                        for y in self.ys[:-1])
        body = (f'<rect x="-7" y="{self.top - 8}" width="14" height="{self.bottom - self.top + 16}" '
                f'fill="{c["head"]}" opacity="0.1"/>'
                f'<path d="M0 {self.top - 8}V{self.bottom + 8}" stroke="{c["head"]}" stroke-width="1.5"/>'
                f'<path d="M-6 {self.top - 15}H6L0 {self.top - 6}Z" fill="{c["head"]}"/>{beads}')
        self.animated += 2
        if self.frozen:
            return f'<g transform="translate({n(x)} 0)"><g opacity="{n(opacity)}">{body}</g></g>'
        delay = f'style="animation-delay:-{secs(ph)}"'
        return (f'<g transform="translate({n(x)} 0)"><g class="s" {delay}>'
                f'<g class="o" opacity="{n(opacity)}" {delay}>{body}</g></g></g>')

    def legend(self) -> str:
        c, t = self.c, self.type
        y, base = 400.0, 404.8
        x = float(X0)
        out = []

        def bars(colour: str) -> None:
            nonlocal x
            for i, h in enumerate((8, 14, 10)):
                out.append(f'<rect x="{n(x + i * 6.5)}" y="{n(y - h / 2)}" width="3" height="{h}" rx="1.5" fill="{colour}"/>')
            x += 24

        def words(key: str) -> None:
            nonlocal x
            out.append(t.draw(key, x, base, 13.5, c["text"]))
            x += t.width(key, 13.5) + 30

        bars(c["q"])
        words("legend:question")
        for i, colour in enumerate((c["idle"], c["hit"], c["idle"])):
            size = 8.6 if i == 1 else 7
            out.append(f'<rect x="{n(x + i * 10.5 + (8.6 - size) / 2)}" y="{n(y - size / 2)}" width="{n(size)}" '
                       f'height="{n(size)}" rx="1.6" fill="{colour}"/>')
        x += 37
        words("legend:passages")
        bars(c["a"])
        words("legend:answer")
        return "".join(out)

    def style(self) -> str:
        c = self.c
        css = [
            f'.q{{fill:{c["q"]}}}.Q{{fill:{c["q_lit"]}}}',
            f'.a{{fill:{c["a"]}}}.A{{fill:{c["a_lit"]}}}',
            f'.i{{fill:{c["idle"]}}}.I{{fill:{c["idle_lit"]}}}',
            f'.x{{fill:{c["hit"]}}}.X{{fill:{c["hit_lit"]}}}',
        ]
        if not self.frozen:
            a = n(X0 - (X0 + (X1 - X0) * (self.phase / SWEEP)))
            b = n(X1 - (X0 + (X1 - X0) * (self.phase / SWEEP)))
            end, fade = 100 * SWEEP / LOOP, 100 * SWEEP * 0.03 / LOOP
            css += [
                f".m{{animation:m {n(LOOP)}s linear infinite}}",
                f".h{{animation:h {n(LOOP)}s linear infinite}}",
                f".s{{animation:s {n(LOOP)}s linear infinite}}",
                f".o{{animation:o {n(LOOP)}s linear infinite}}",
                keyframes("m", MARK),
                keyframes("h", HIT),
                f"@keyframes s{{0%{{transform:translateX({a}px)}}{n(end)}%{{transform:translateX({b}px)}}"
                f"100%{{transform:translateX({b}px)}}}}",
                f"@keyframes o{{0%{{opacity:0}}{n(fade)}%{{opacity:1}}{n(end - fade)}%{{opacity:1}}"
                f"{n(end)}%{{opacity:0}}100%{{opacity:0}}}}",
                "@media (prefers-reduced-motion:reduce){.m,.h,.s,.o{animation:none}}",
            ]
        return "<style>" + "".join(css) + "</style>"

    def render(self) -> str:
        c, person = self.c, self.p["person"]
        if self.phase > SWEEP and not self.frozen:
            raise SystemExit("PHASE0 must fall inside the sweep so the first frame shows the playhead")
        staves = "".join(self.stave(i) for i in range(len(self.active))) + self.private_stave()
        title, frame, playhead, legend = self.title_block(), self.frame(), self.playhead(), self.legend()
        gradient = (f'<linearGradient id="ng" gradientUnits="userSpaceOnUse" x1="{MARGIN}" x2="{MARGIN + 360}">'
                    f'<stop offset="0" stop-color="{c["name0"]}"/><stop offset="1" stop-color="{c["name1"]}"/>'
                    f"</linearGradient>")
        return "".join((
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
            f'role="img" aria-labelledby="t d">',
            f'<title id="t">{esc(person["name"])}</title>',
            f'<desc id="d">{esc(self.p["cover"]["alt"])}</desc>',
            self.style(),
            f"<defs>{gradient}{self.type.defs()}{''.join(self.defs)}</defs>",
            f'<rect x="0.5" y="0.5" width="{W - 1}" height="{H - 1}" rx="16" fill="{c["paper"]}" stroke="{c["edge"]}"/>',
            title, frame, staves, playhead, legend,
            "</svg>\n",
        ))


def esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def load() -> tuple[dict, dict]:
    profile = tomllib.loads((ROOT / "profile.toml").read_text(encoding="utf-8"))
    type_data = json.loads((ROOT / "data" / "type.json").read_text(encoding="utf-8"))
    return profile, type_data


def engrave(theme: str, freeze: float | None = None) -> tuple[str, int]:
    """Return (svg, number of animated nodes) for one theme."""
    cover = Cover(*load(), theme, freeze)
    return cover.render(), cover.animated


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--freeze", type=float, metavar="T",
                    help="write stills of the animation at T seconds into preview/ instead of assets/")
    args = ap.parse_args()
    out_dir = ROOT / ("preview" if args.freeze is not None else "assets")
    out_dir.mkdir(exist_ok=True)
    for theme in ("dark", "light"):
        svg, animated = engrave(theme, args.freeze)
        suffix = f"-t{args.freeze:g}" if args.freeze is not None else ""
        path = out_dir / f"partitura-{theme}{suffix}.svg"
        path.write_text(svg, encoding="utf-8", newline="\n")
        print(f"{path.relative_to(ROOT)}: {len(svg.encode('utf-8'))} bytes, {animated} animated nodes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
