"""Command line. Every command takes --json, so any AI agent with a shell can use it."""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict
from pathlib import Path

from .config import load_music_dir

EXAMPLES = """examples:
  ytmp3                                            open the window
  ytmp3 get "https://youtu.be/..." "Portishead - Glory Box"
  ytmp3 get --file songs.txt --folder "Road trip"  one link or song per line
  ytmp3 artist "Portishead" --list                 look before downloading
  ytmp3 artist "Portishead"                        every song, sorted by album
  ytmp3 artist "Portishead" --album Dummy
"""


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ytmp3",
        description="Download music from YouTube as MP3.",
        epilog=EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(dest="command", metavar="command")
    commands.add_parser("gui", help="open the window (default)")
    commands.add_parser("mcp", help="run as an MCP server, for AI models")

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="print the result as JSON")
    saving = argparse.ArgumentParser(add_help=False)
    saving.add_argument("--output", type=Path, help="music directory (default: the one set in the window)")

    get = commands.add_parser("get", parents=[common, saving], help="download links or songs by name")
    get.add_argument("items", nargs="*", help='YouTube links or "Artist - Title"')
    get.add_argument("--file", help="read items from a text file, one per line (- for stdin)")
    get.add_argument("--folder", default="", help="subfolder to save in, e.g. a playlist name")

    artist = commands.add_parser("artist", parents=[common, saving], help="download an artist's whole catalogue")
    artist.add_argument("name")
    artist.add_argument("--album", action="append", help="only this album (repeatable)")
    artist.add_argument("--no-singles", action="store_true", help="albums only")
    artist.add_argument("--alternates", action="store_true", help="include live versions, remixes and demos")
    artist.add_argument("--list", action="store_true", help="show the songs without downloading")

    search = commands.add_parser("search", parents=[common], help="search YouTube Music for songs")
    search.add_argument("query")
    return parser


def _print_json(data) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _run_job(downloader, job, quiet: bool) -> None:
    reported = set()
    while True:
        finished = job.finished
        for n, item in enumerate(job.items):
            if n not in reported and item.status in ("done", "exists", "failed", "cancelled"):
                reported.add(n)
                if not quiet:
                    note = f"  ({item.error})" if item.error else ""
                    print(f"[{len(reported)}/{len(job.items)}] {item.status:9} {item.track.label}{note}", flush=True)
        if finished:
            return
        time.sleep(0.3)


def _get(args) -> int:
    from .catalog import resolve_all, split_lines
    from .downloader import Downloader

    queries = list(args.items)
    if args.file:
        text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8-sig")
        queries += split_lines(text)
    if not queries:
        print("Nothing to download: give links or song names, or use --file.", file=sys.stderr)
        return 2
    resolutions = resolve_all(queries)
    problems = [r for r in resolutions if r.error]
    if not args.json:
        for r in problems:
            print(f"skipped   {r.query}  ({r.error})")
            for c in r.candidates[:3]:
                print(f"            maybe: {c.label}  {c.url}")
    downloader = Downloader(args.output or load_music_dir())
    job = downloader.submit([t for r in resolutions for t in r.tracks], args.folder)
    _run_job(downloader, job, args.json)
    if args.json:
        _print_json(job.summary() | {"not_found": [describe_problem(r) for r in problems]})
    else:
        print(f"Saved in {job.folder}")
    return 1 if problems or job.count("failed") else 0


def describe_problem(r) -> dict:
    return {
        "query": r.query,
        "reason": r.error,
        "candidates": [{"song": c.label, "url": c.url} for c in r.candidates],
    }


def _artist(args) -> int:
    from .catalog import artist_songs
    from .downloader import Downloader

    found = artist_songs(args.name, args.album, not args.no_singles, args.alternates)
    if args.list:
        if args.json:
            _print_json(asdict(found))
            return 0
        album = None
        for t in found.tracks:
            if t.album != album:
                album = t.album
                print(f"\n{album} ({t.year})")
            print(f"  {t.number:>2} {t.title}")
        print(f"\n{found.artist}: {len(found.tracks)} songs, {len(found.skipped)} live/remix/demo versions left out")
        return 0
    if not args.json:
        print(f"{found.artist}: {len(found.tracks)} songs")
    downloader = Downloader(args.output or load_music_dir())
    job = downloader.submit(found.tracks, found.artist, by_album=True)
    _run_job(downloader, job, args.json)
    if args.json:
        _print_json(job.summary())
    else:
        print(f"Saved in {job.folder}")
    return 1 if job.count("failed") else 0


def _search(args) -> int:
    from .catalog import search_songs

    results = search_songs(args.query, limit=10)
    if args.json:
        _print_json([asdict(t) | {"url": t.url} for t in results])
    else:
        for t in results:
            print(f"{t.url}  {t.label}" + (f"  [{t.album}]" if t.album else ""))
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        # Windows would otherwise use a legacy encoding that can't hold every song title.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = _parser().parse_args(argv)
    if args.command in (None, "gui"):
        from .gui import main as gui

        gui()
        return 0
    if args.command == "mcp":
        from .mcp_server import main as mcp

        mcp()
        return 0
    from .catalog import CatalogError

    try:
        return {"get": _get, "artist": _artist, "search": _search}[args.command](args)
    except (CatalogError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Stopped. Run the same command again to pick up where it left off.", file=sys.stderr)
        return 130
