"""MCP server: lets an AI model find and download music."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from . import catalog
from .cli import describe_problem
from .config import load_music_dir
from .downloader import Downloader

server = MCPServer(
    "ytmp3",
    instructions="""Downloads music from YouTube as tagged MP3 files on the user's computer.

- A list of songs, or a mood or theme you turn into a list: download_songs with "Artist - Title" entries.
- "All of X's songs" or a particular album: download_artist. Don't list the songs from memory.
- Downloads run in the background. Call download_status until finished is true, then report
  what was saved and anything that failed or wasn't found.
- Songs already on disk are skipped, so repeating a call resumes it.""",
)

_downloader: Downloader | None = None


def _get_downloader() -> Downloader:
    global _downloader
    music_dir = load_music_dir()
    if _downloader is None:
        _downloader = Downloader(music_dir)
    _downloader.music_dir = music_dir  # the user may have changed it in the window
    return _downloader


@contextmanager
def _explain_errors():
    """Only a ToolError's message reaches the model; other exceptions are hidden from it."""
    try:
        yield
    except Exception as e:
        raise ToolError(str(e) or type(e).__name__) from e


def _song(t: catalog.Track) -> dict:
    return {"song": t.label, "album": t.album, "url": t.url}


@server.tool()
def search_songs(query: str, limit: Annotated[int, Field(ge=1, le=20)] = 5) -> list[dict]:
    """Search YouTube Music for songs. Only needed to choose between versions or
    settle an unclear match: download_songs already searches by name."""
    with _explain_errors():
        return [_song(t) for t in catalog.search_songs(query, limit)]


@server.tool()
def download_songs(
    songs: Annotated[
        list[str],
        Field(description='Each entry is "Artist - Title" or a YouTube video, playlist, album or channel link'),
    ],
    folder: Annotated[str, Field(description="Subfolder to save in, such as a playlist name")] = "",
) -> dict:
    """Download songs as MP3. Returns at once with a job_id for download_status.

    Check `matched` to see what each entry resolved to. Entries in `not_found` were NOT
    downloaded; if one of its candidates is right, call this again with that url.
    """
    resolutions = catalog.resolve_all(songs)
    tracks = [t for r in resolutions for t in r.tracks]
    result: dict = {
        "matched": {
            r.query: r.tracks[0].label if len(r.tracks) == 1 else f"{len(r.tracks)} songs"
            for r in resolutions
            if r.tracks
        },
        "not_found": [describe_problem(r) for r in resolutions if r.error],
    }
    if tracks:
        result["job"] = _get_downloader().submit(tracks, folder).summary()
    return result


@server.tool()
def download_artist(
    artist: str,
    albums: Annotated[list[str] | None, Field(description="Only these albums; leave out for everything")] = None,
    include_singles: bool = True,
    include_alternates: Annotated[bool, Field(description="Also live versions, remixes and demos")] = False,
    preview: Annotated[bool, Field(description="List the songs without downloading")] = False,
) -> dict:
    """Download everything an artist or band has released, or just some albums, each
    song once, sorted into album folders. Returns at once with a job_id for download_status.

    If `artist` in the result isn't who the user meant, cancel the job and look at `other_artists`.
    """
    with _explain_errors():
        found = catalog.artist_songs(artist, albums, include_singles, include_alternates)
    by_album: dict[str, list[str]] = {}
    for t in found.tracks:
        by_album.setdefault(f"{t.album} ({t.year})", []).append(t.title)
    result = {
        "artist": found.artist,
        "other_artists": found.other_artists,
        "song_count": len(found.tracks),
        "albums": by_album if preview else {name: len(songs) for name, songs in by_album.items()},
        "alternate_versions_left_out": found.skipped if preview else len(found.skipped),
        "unavailable": found.unavailable,
    }
    if not preview and found.tracks:
        result["job"] = _get_downloader().submit(found.tracks, found.artist, by_album=True).summary()
    return result


@server.tool()
def download_status(
    job_id: str,
    wait_seconds: Annotated[int, Field(ge=0, le=45, description="Wait up to this long for it to finish")] = 30,
) -> dict:
    """Progress of a download job, and the reason for each failure."""
    job = _job(job_id)
    job.wait(wait_seconds)
    return job.summary()


@server.tool()
def cancel_download(job_id: str) -> dict:
    """Stop a download job. Songs already saved are kept."""
    job = _job(job_id)
    job.cancel()
    job.wait(10)
    return job.summary()


def _job(job_id: str):
    jobs = _get_downloader().jobs
    if job_id not in jobs:
        raise ToolError(f"No job {job_id!r}. Jobs in this session: {', '.join(jobs) or 'none'}")
    return jobs[job_id]


def main() -> None:
    server.run("stdio")
