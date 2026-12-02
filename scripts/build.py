#!/usr/bin/env python3
"""Write README.md and llms.txt from profile.toml.

    python3 scripts/build.py

Both files are generated in full; edit profile.toml, never the outputs.
Standard library only.

GitHub strips style= and class= from a README, so the layout uses only what
survives its sanitiser: <picture> for the light/dark cover, <samp>, <sub>,
<br> and plain Markdown. There are no tables and no side-by-side images, so
the page is a single column on a phone.
"""
from __future__ import annotations

import pathlib
import sys
import tomllib

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOT = " · "


def load() -> dict:
    return tomllib.loads((ROOT / "profile.toml").read_text(encoding="utf-8"))


def repo_url(profile: dict, repo: str) -> str:
    return f"https://github.com/{profile['person']['github']}/{repo}"


def own(profile: dict) -> str:
    user = profile["person"]["github"]
    return f"{user}/{user}"


def raw_url(profile: dict, path: str) -> str:
    """Plain-text address of a file in this repository (HEAD is the default branch)."""
    return f"https://raw.githubusercontent.com/{own(profile)}/HEAD/{path}"


def blob_url(profile: dict, path: str) -> str:
    return f"https://github.com/{own(profile)}/blob/HEAD/{path}"


def public_repos(profile: dict) -> list[str]:
    """Every repository the profile links to, in order of appearance."""
    repos = [s["repo"] for s in profile["stave"] if not s.get("private")]
    repos += [a["repo"] for a in profile["also"]]
    return repos


def allowed_urls(profile: dict) -> list[str]:
    """The whitelist: nothing else may be linked from any published file."""
    user = profile["person"]["github"]
    urls = [profile["links"]["portfolio"], profile["links"]["linkedin"],
            f"https://github.com/{user}", f"https://github.com/{own(profile)}",
            raw_url(profile, "llms.txt"), raw_url(profile, "AGENTS.md"),
            blob_url(profile, "scripts/engrave.py")]
    urls += [repo_url(profile, r) for r in public_repos(profile)]
    return urls


def samp(items: list[str]) -> str:
    return f"<samp>{DOT.join(items)}</samp>"


def readme(p: dict) -> str:
    person, links, text = p["person"], p["links"], p["text"]
    out = [
        "<!-- Generated from profile.toml by scripts/build.py. Edit profile.toml, not this file. -->",
        f'<a href="{links["portfolio"]}">',
        "  <picture>",
        '    <source media="(prefers-color-scheme: dark)" srcset="./assets/partitura-dark.svg">',
        f'    <img src="./assets/partitura-light.svg" width="100%" alt="{p["cover"]["alt"]}">',
        "  </picture>",
        "</a>",
        "",
        f"<sub>{text['reading_key']}</sub>",
        "",
        f"**{person['name']}.** {person['headline']}",
        "",
        f"{person['location']}{DOT}[Portfolio]({links['portfolio']}){DOT}[LinkedIn]({links['linkedin']})",
        "",
        "### Selected work",
        "",
        "The staves, top to bottom. Every link is a public repository.",
        "",
    ]
    number = 0
    kind = None
    for stave in p["stave"]:
        if stave.get("private"):
            continue
        if stave["kind"] != kind:
            kind = stave["kind"]
            family = p["families"][kind]
            out += [f"**{family['tag'].capitalize()}**{DOT}{samp(family['stack'])}", ""]
        number += 1
        out.append(f"{number}. **[{stave['repo']}]({repo_url(p, stave['repo'])})**{DOT}{stave['label']}<br>{stave['summary']}")
        nxt = p["stave"][p["stave"].index(stave) + 1]
        if nxt.get("private") or nxt["kind"] != kind:
            out.append("")
    out += ["**Also**", ""]
    for item in p["also"]:
        out.append(f"- **[{item['title']}]({repo_url(p, item['repo'])})**<br>{item['summary']}<br>{samp(item['stack'])}")
    out += ["", "### Now", "", text["now"], "", "### Beyond the repos", "", " ".join(text["beyond"]), "", "### Stack", ""]
    rows = [f"**{row['name']}**&nbsp; {samp(row['items'])}" for row in p["stack"]]
    out.append("<br>\n".join(rows))
    agents = text["agents"].format(
        llms=f"[`llms.txt`]({raw_url(p, 'llms.txt')})",
        agents=f"[`AGENTS.md`]({raw_url(p, 'AGENTS.md')})",
    )
    colophon = text["colophon"].format(
        engrave=f'<a href="{blob_url(p, "scripts/engrave.py")}">scripts/engrave.py</a>')
    out += ["", "### For agents", "", agents, "", f"<sub>{colophon}<br>{text['signoff']}</sub>", ""]
    return "\n".join(out)


def llms(p: dict) -> str:
    person, links, text = p["person"], p["links"], p["text"]
    out = [
        f"# {person['name']}",
        "",
        f"> {person['headline']} Based in {person['location']}.",
        "",
        f"This file states the same facts as the profile at https://github.com/{person['github']} in plain text.",
        f"It is generated from profile.toml in https://github.com/{own(p)}.",
        "",
        "## Selected work",
        "",
    ]
    for stave in p["stave"]:
        if stave.get("private"):
            continue
        family = p["families"][stave["kind"]]
        out.append(f"- [{stave['repo']}]({repo_url(p, stave['repo'])}) ({stave['kind']}): {stave['summary']} "
                   f"Stack: {', '.join(family['stack'])}.")
    for item in p["also"]:
        out.append(f"- [{item['title']}]({repo_url(p, item['repo'])}): {item['summary']} Stack: {', '.join(item['stack'])}.")
    out += ["", "## Now", "", text["now"], "", "## Beyond the repositories", ""]
    out += [f"- {line}" for line in text["beyond"]]
    out += ["", "## Stack", ""]
    out += [f"- {row['name']}: {', '.join(row['items'])}" for row in p["stack"]]
    out += ["", "## Contact", "", f"- Portfolio: {links['portfolio']}", f"- LinkedIn: {links['linkedin']}", ""]
    return "\n".join(out)


def main() -> int:
    profile = load()
    for name, content in (("README.md", readme(profile)), ("llms.txt", llms(profile))):
        (ROOT / name).write_text(content, encoding="utf-8", newline="\n")
        print(f"{name}: {len(content.encode('utf-8'))} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
