#!/usr/bin/env python3
"""One-off repair: 青之箱 Season 01 episodes appended past E37.

What happened (2026-12-29): the show already held season 2 as
S01E26-E37 (absolute numbering).  Season 1 BD rips named
``[Magic-Raws] アオのハコ #01「...」.mkv`` were dropped in, but
orz did not recognise the ``#NN`` episode marker, so all 25
files looked unnumbered and gap-fill appended them after the
last episode present: #01 -> S01E38, #02 -> S01E39, ...,
#25 -> S01E62 (gap-fill assigns in sorted filename order, and
the names are zero-padded, so the order is preserved).
v2.9.1 teaches the parser ``#NN``; this tool renumbers the
appended block back to S01E01-E25, with episode titles from
the local ``.orz/episodes.json`` cache.

Safety gates — the tool changes nothing and reports instead
when any of these fail:
  * exactly 25 title-less ``青之箱 - S01E<nn>.<video>`` files,
    forming one contiguous block;
  * S01E26-E37 (season 2, with titles) present;
  * no S01E01-E25 files already in the folder (targets free).

Before running for real, verify the assignment order in the
container log (``#01`` must have become E38, ``#25`` E62):

    docker logs orz 2>&1 | grep "アオのハコ"

Usage (inside the container, or anywhere the media is mounted):

    python3 tools/fix_bluebox_s1.py --dry-run   # print the mapping
    python3 tools/fix_bluebox_s1.py             # do it

An explicit show folder may be given as an argument; otherwise
/media/Anime and "/media/TV show" are searched for 青之箱*.
After renaming, ``.orz/state.json`` and ``.orz/snapshots.json``
are deleted: the fingerprint mappings recorded for the wrong
episodes must not be reused.
"""
from __future__ import annotations

import json
import os
import re
import sys

VIDEO_EXTS = {"mkv", "mp4", "avi", "mov", "ts", "m2ts", "wmv", "mpg", "mpeg"}
SUBTITLE_EXTS = {"srt", "ass", "ssa", "vtt", "sub"}
# 青之箱 - S01E38.mkv / 青之箱 - S01E38.zh.srt (no episode title:
# gap-fill past the TMDB cache produces title-less names)
APPENDED_RE = re.compile(r"^青之箱 - S01E(\d+)((?:\.[^.]+)?\.[^.]+)$")
TITLED_RE = re.compile(r"^青之箱 - S01E(\d+) - .+\.[^.]+$")


def find_show_dir(argv: list[str]) -> str | None:
    if argv:
        return argv[0]
    for root in ("/media/Anime", "/media/TV show"):
        if not os.path.isdir(root):
            continue
        for name in sorted(os.listdir(root)):
            if name.startswith("青之箱"):
                return os.path.join(root, name)
    return None


def load_titles(show_dir: str) -> dict[int, str]:
    path = os.path.join(show_dir, ".orz", "episodes.json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return {int(k): v for k, v in
                data.get("seasons", {}).get("1", {}).items()}
    except (OSError, json.JSONDecodeError, ValueError):
        return {}


def main(argv: list[str]) -> int:
    dry_run = "--dry-run" in argv
    args = [a for a in argv if a != "--dry-run"]
    show_dir = find_show_dir(args)
    if not show_dir or not os.path.isdir(show_dir):
        print(f"Show folder not found: {show_dir!r} "
              "(pass it as an argument)")
        return 1
    season_dir = os.path.join(show_dir, "Season 01")
    if not os.path.isdir(season_dir):
        print(f"No Season 01 folder in {show_dir}")
        return 1
    names = sorted(os.listdir(season_dir))

    appended: dict[int, list[str]] = {}   # episode -> filenames
    titled: set[int] = set()
    for name in names:
        m = APPENDED_RE.match(name)
        if m:
            ext = name.rsplit(".", 1)[-1].lower()
            if ext in VIDEO_EXTS | SUBTITLE_EXTS:
                appended.setdefault(int(m.group(1)), []).append(name)
            continue
        m = TITLED_RE.match(name)
        if m:
            titled.add(int(m.group(1)))

    videos = sorted(ep for ep, files in appended.items()
                    if any(f.rsplit(".", 1)[-1].lower() in VIDEO_EXTS
                           for f in files))
    problems = []
    if len(videos) != 25:
        problems.append(f"expected 25 appended videos, found "
                        f"{len(videos)}: {videos}")
    elif videos != list(range(videos[0], videos[0] + 25)):
        problems.append(f"appended block is not contiguous: {videos}")
    missing_s2 = [ep for ep in range(26, 38) if ep not in titled]
    if missing_s2:
        problems.append(f"season 2 episodes missing from folder: "
                        f"{missing_s2}")
    clash = [ep for ep in range(1, 26) if ep in titled or ep in appended]
    if clash:
        problems.append(f"S01E01-E25 targets already occupied: {clash}")
    if problems:
        print("Not touching anything — the folder does not match the "
              "expected shape:")
        for p in problems:
            print(f"  - {p}")
        print("Send this output back instead of forcing it.")
        return 1

    titles = load_titles(show_dir)
    if not titles:
        print("No episode titles in .orz/episodes.json; "
              "renaming without titles.")
    start = videos[0]
    plan: list[tuple[str, str]] = []
    for ep in videos:
        new_ep = ep - start + 1
        title = titles.get(new_ep, "")
        base = f"青之箱 - S01E{new_ep:02d}" + (f" - {title}" if title else "")
        for name in appended[ep]:
            tail = APPENDED_RE.match(name).group(2)
            plan.append((name, base + tail))
    for old, new in plan:
        if os.path.exists(os.path.join(season_dir, new)):
            print(f"Target already exists, stopping: {new}")
            return 1
    for old, new in plan:
        print(f"{'[dry-run] ' if dry_run else ''}{old} -> {new}")
        if not dry_run:
            os.rename(os.path.join(season_dir, old),
                      os.path.join(season_dir, new))
    if dry_run:
        print(f"[dry-run] {len(plan)} file(s) would be renamed; "
              "nothing changed.")
        return 0
    for state in ("state.json", "snapshots.json"):
        path = os.path.join(show_dir, ".orz", state)
        if os.path.exists(path):
            os.remove(path)
            print(f"Removed {path} (stale mappings/snapshots)")
    print(f"Renamed {len(plan)} file(s): S01E{start}-S01E{start + 24} "
          "-> S01E01-S01E25.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
