# Working in this repository

This repository is a GitHub profile. Everything a visitor sees is generated from one file.

## Where things live

- `profile.toml` holds every fact: the staves on the cover, the project list, the prose, the links.
- `README.md` and `llms.txt` are written in full by `scripts/build.py`.
- `assets/partitura-dark.svg` and `assets/partitura-light.svg` are written by `scripts/engrave.py`.
- `data/type.json` holds the outlines of the text drawn on the cover, written by `scripts/outline_text.py`.

Do not edit generated files by hand; the checks compare them with a fresh build and fail on any difference.

## Making a change

1. Edit `profile.toml`.
2. If a string drawn on the cover changed (the name, the role, a stave label, the legend), run `scripts/outline_text.py` first. It needs the Inter font files and two packages; its docstring has the commands.
3. Run `python3 scripts/build.py` and `python3 scripts/engrave.py`.
4. Run `python3 scripts/check.py`.
5. Read the diff before committing.

## Rules

- Every repository and every URL on the profile must be listed in `profile.toml`. Do not add facts, names or links that are not there.
- The stave order on the cover and the order of the "Selected work" list are the same list; change them together, in `profile.toml`.
- A stave gets retrieved-passage squares (`retrieval = true`) only if its repository contains a vector store.
- No e-mail addresses anywhere in the repository. Commits use the owner's GitHub noreply address.
- The cover must stay self-contained: no scripts, no external resources, CSS animation only, and it must hold still under `prefers-reduced-motion`.
- The README uses only markup that GitHub keeps: no `style` or `class` attributes, no inline `<svg>`, no tables.
