"""CLI — for manual use and troubleshooting.

Normal operation needs no commands: the Docker image's default
command is ``watch``, which monitors the show roots (and movie
roots, when configured) with inotify (events only, no polling,
no catch-up scan) in the background and renames offline.

Commands:
    create <show-folder>    TMDB lookup, write tvshow.nfo + season
                            folders + .orz/episodes.json (new show)
    create --movie <folder> TMDB movie lookup by folder name,
                            write movie.nfo (new movie)
    refresh <show-folder>   Re-fetch a show from TMDB, rewrite nfo +
                            episode cache (new season / fixed titles /
                            missing cache).  The only other command
                            that calls TMDB.
    refresh --movie <folder>
                            Re-fetch a movie from TMDB, rewrite
                            movie.nfo
    folder <season-folder>  Rename files in one Season folder, OFFLINE
                            (reads tvshow.nfo + .orz/episodes.json only;
                            no TMDB, no API key needed).  A movie
                            folder (movie.nfo inside) renames to
                            ``Title (Year)`` instead, also offline.
    dry-run <folder>        Same as folder, but changes nothing
    scan                    One manual pass over the watch roots —
                            catches up files that arrived while the
                            container was down (the watcher itself
                            never scans on its own)
    watch                   Watch for events (this is what Docker runs)

Environment:
    TMDB_API_KEY       required for create / refresh / scan / watch
                       (NOT needed for folder / dry-run: offline)
    TMDB_LANGUAGE      default zh-CN
    ORZ_WATCH_DIRS     comma-separated show roots,
                       default /media/anime,/media/tv-series
    ORZ_MOVIE_DIRS     comma-separated movie roots (one folder per
                       movie), default empty = movies off
    ORZ_CACHE_DIR      TMDB HTTP response cache, default ./var/cache
    ORZ_STABLE_SECONDS file size/mtime unchanged window, default 5
"""
from __future__ import annotations

import json
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.nfo import movie_nfo_path  # noqa: E402
from app.tmdb import TmdbClient  # noqa: E402
from app.watcher import (  # noqa: E402
    DEFAULT_ROOTS, EventWatcher, Watcher,
    create_movie, create_show, process_movie_folder,
    process_season_folder, refresh_movie, refresh_show,
)

HELP = """Usage: orz <command> [arguments]

  orz create <show-folder>     New show: TMDB lookup, nfo + season folders
  orz create --movie <folder>  New movie: TMDB lookup by folder name, movie.nfo
  orz refresh <show-folder>    Re-fetch a show from TMDB (nfo + episode cache)
  orz refresh --movie <folder> Re-fetch a movie from TMDB (movie.nfo)
  orz folder <folder>          Rename files in one Season or movie folder (offline)
  orz dry-run <folder>         Show what `folder` would rename, change nothing
  orz scan                     One manual pass over the watch roots
  orz watch                    Watch for events (the Docker default)

Normal use: no commands. Start the container and it watches the
show roots (ORZ_WATCH_DIRS) and movie roots (ORZ_MOVIE_DIRS) on
its own — events only, no polling, no catch-up scan.  Files that
arrived while the container was down are caught up with `orz scan`.
"""


def _client() -> TmdbClient:
    key = os.environ.get("TMDB_API_KEY")
    if not key:
        print("Error: TMDB_API_KEY is not set.", file=sys.stderr)
        sys.exit(1)
    return TmdbClient(key, os.environ.get("TMDB_LANGUAGE", "zh-CN"),
                      os.environ.get("ORZ_CACHE_DIR"))


def _roots() -> list[str]:
    raw = os.environ.get("ORZ_WATCH_DIRS")
    return [p.strip() for p in raw.split(",") if p.strip()] if raw else DEFAULT_ROOTS


def _movie_roots() -> list[str]:
    raw = os.environ.get("ORZ_MOVIE_DIRS")
    return [p.strip() for p in raw.split(",") if p.strip()] if raw else []


def _folder_command(folder: str, dry_run: bool) -> int:
    # Offline on purpose: no TMDB client, no API key needed.  A
    # folder holding movie.nfo is a movie folder; anything else is
    # treated as a Season folder.
    if os.path.exists(movie_nfo_path(folder)):
        result = process_movie_folder(folder, dry_run=dry_run)
    else:
        result = process_season_folder(folder, dry_run=dry_run)
    if result is None:
        return 1
    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    return 0


def _watcher(dry_run: bool = False):
    # Events only: if inotify is unavailable the watcher exits
    # with a clear error instead of silently falling back to
    # polling (there is no polling mode by design).
    try:
        return EventWatcher(
            _client(), _roots(),
            stable_seconds=float(os.environ.get("ORZ_STABLE_SECONDS", "5")),
            dry_run=dry_run,
            movie_roots=_movie_roots(),
        )
    except OSError as e:
        print(f"Error: inotify unavailable ({e}) — orz watches by "
              "events only and does not fall back to polling.",
              file=sys.stderr)
        sys.exit(1)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(HELP)
        return 0 if argv else 1
    cmd = argv[0]
    is_movie = "--movie" in argv[1:]
    args = [a for a in argv[1:] if a != "--movie"]
    if cmd == "create" and len(args) == 1:
        create = create_movie if is_movie else create_show
        return 0 if create(args[0], _client()) else 1
    if cmd == "refresh" and len(args) == 1:
        refresh = refresh_movie if is_movie else refresh_show
        return 0 if refresh(args[0], _client()) else 1
    if cmd == "folder" and len(args) == 1:
        return _folder_command(args[0], dry_run=False)
    if cmd == "dry-run" and len(args) == 1:
        return _folder_command(args[0], dry_run=True)
    if cmd == "scan":
        # Two passes: the first records snapshots / file states, the
        # second processes folders that are already stable (so a
        # one-shot `scan` catches up instead of only observing).
        # This is the only scan in orz, and it only runs when the
        # user asks for it — the watcher itself never scans.
        watcher = Watcher(
            _client(), _roots(),
            stable_seconds=float(os.environ.get("ORZ_STABLE_SECONDS", "5")),
            dry_run="--dry-run" in argv,
            movie_roots=_movie_roots(),
        )
        watcher.scan_once()
        watcher.scan_once()
        return 0
    if cmd == "watch":
        _watcher().watch()
        return 0
    print(f"Unknown command '{cmd}'.", file=sys.stderr)
    print(HELP, file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
