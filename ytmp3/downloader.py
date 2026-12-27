"""Download tracks as tagged MP3 files in background threads.

The GUI, the CLI and the MCP server all work the same way: `submit()` returns
a Job straight away, and they poll it for progress.
"""

from __future__ import annotations

import atexit
import itertools
import os
import queue
import re
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import yt_dlp
from mutagen.id3 import APIC, ID3, TALB, TDRC, TIT2, TPE1, TRCK, TXXX, ID3NoHeaderError
from yt_dlp.utils import sanitize_filename

from .catalog import Track
from .ytdlp import base_options, error_text

WORKERS = 3
FINISHED = {"done", "exists", "failed", "cancelled"}
_ID_TAG = "youtube_id"
# Windows limits a whole path to 260 characters, Linux and macOS a single name to 255 bytes.
MAX_NAME_BYTES = 70 if os.name == "nt" else 150
_WINDOWS_RESERVED = re.compile(r"(?:con|prn|aux|nul|com\d|lpt\d)(?:\..*)?", re.I)


@dataclass
class Item:
    track: Track
    folder: Path
    filename: str
    status: str = "queued"  # queued, downloading, converting, or one of FINISHED
    percent: int = 0
    path: Path | None = None
    error: str = ""


@dataclass
class Job:
    id: str
    folder: Path
    items: list[Item]
    cancelled: threading.Event = field(default_factory=threading.Event)

    @property
    def finished(self) -> bool:
        return all(i.status in FINISHED for i in self.items)

    def count(self, *statuses: str) -> int:
        return sum(i.status in statuses for i in self.items)

    def cancel(self) -> None:
        """Drop everything still waiting; downloads in progress stop within seconds."""
        self.cancelled.set()
        for item in self.items:
            if item.status == "queued":
                item.status = "cancelled"

    def wait(self, timeout: float | None = None) -> bool:
        deadline = None if timeout is None else time.monotonic() + timeout
        while not self.finished:
            if deadline is not None and time.monotonic() >= deadline:
                return False
            time.sleep(0.2)
        return True

    def summary(self) -> dict:
        return {
            "job_id": self.id,
            "finished": self.finished,
            "total": len(self.items),
            "downloaded": self.count("done"),
            "already_had": self.count("exists"),
            "failed": self.count("failed"),
            "cancelled": self.count("cancelled"),
            "remaining": len(self.items) - self.count(*FINISHED),
            "folder": str(self.folder),
            "failures": [
                {"song": i.track.label, "url": i.track.url, "error": i.error}
                for i in self.items
                if i.status == "failed"
            ],
        }


def safe_name(name: str, max_bytes: int = MAX_NAME_BYTES) -> str:
    """A single safe path component: no separators, no "..", not too long."""
    name = sanitize_filename(name).strip(" .")
    name = name.encode()[:max_bytes].decode(errors="ignore").strip(" .") or "Unknown"
    return f"_{name}" if _WINDOWS_RESERVED.fullmatch(name) else name


class Downloader:
    def __init__(self, music_dir: Path, workers: int = WORKERS):
        self.music_dir = Path(music_dir)
        self.jobs: dict[str, Job] = {}
        self._ids = itertools.count(1)
        self._queue: queue.Queue[tuple[Job, Item]] = queue.Queue()
        self._claimed: dict[Path, str] = {}
        self._lock = threading.Lock()
        self._tmp = Path(tempfile.mkdtemp(prefix="ytmp3-"))
        atexit.register(shutil.rmtree, self._tmp, ignore_errors=True)
        # Daemon threads: closing the program stops the downloads.
        for _ in range(workers):
            threading.Thread(target=self._work, daemon=True).start()

    def submit(self, tracks: list[Track], folder: str = "", by_album: bool = False) -> Job:
        """Queue tracks for download.

        Files go to <music_dir>/<folder>/Artist - Title.mp3 or, with by_album,
        to <music_dir>/<folder>/<album>/NN Title.mp3.
        """
        base = self.music_dir / safe_name(folder) if folder else self.music_dir
        # Albums are listed before singles, so when they share a video the first one wins.
        unique: dict[str, Track] = {}
        for t in tracks:
            unique.setdefault(t.video_id, t)
        items = []
        for t in unique.values():
            if by_album and t.album:
                number = f"{t.number:02d} " if t.number else ""
                items.append(Item(t, base / safe_name(t.album), safe_name(number + t.title)))
            else:
                items.append(Item(t, base, safe_name(t.label)))
        with self._lock:
            job = Job(str(next(self._ids)), base, items)
            self.jobs[job.id] = job
        for item in items:
            self._queue.put((job, item))
        return job

    def _work(self) -> None:
        while True:
            job, item = self._queue.get()
            if job.cancelled.is_set():
                item.status = "cancelled"
                continue
            try:
                self._download(job, item)
            except Exception as e:
                if job.cancelled.is_set():
                    item.status = "cancelled"
                else:
                    item.error = error_text(e)
                    item.status = "failed"

    def _destination(self, item: Item) -> Path:
        """Where the file goes; a different video with the same name gets its id appended."""
        video_id = item.track.video_id
        path = item.folder / f"{item.filename}.mp3"
        with self._lock:
            owner = self._claimed.get(path) or (_read_id(path) if path.exists() else video_id)
            if owner and owner != video_id:
                path = item.folder / f"{item.filename} [{video_id}].mp3"
            self._claimed[path] = video_id
        return path

    def _download(self, job: Job, item: Item) -> None:
        track = item.track
        item.path = self._destination(item)
        if item.path.exists():
            item.percent, item.status = 100, "exists"
            return
        if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
            raise RuntimeError("ffmpeg is not installed. See Install in README.md")
        item.status = "downloading"

        def progress(update: dict) -> None:
            if job.cancelled.is_set():
                raise yt_dlp.utils.DownloadCancelled()
            total = update.get("total_bytes") or update.get("total_bytes_estimate")
            if total:
                item.percent = min(99, int(100 * update.get("downloaded_bytes", 0) / total))
            if update["status"] == "finished":
                item.status = "converting"

        with tempfile.TemporaryDirectory(dir=self._tmp) as tmp:
            options = base_options() | {
                "format": "bestaudio/best",
                "outtmpl": f"{tmp}/audio.%(ext)s",
                "noplaylist": True,
                "writethumbnail": True,
                "progress_hooks": [progress],
                "postprocessors": [
                    {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "0"},
                    {"key": "FFmpegThumbnailsConvertor", "format": "jpg"},
                ],
                # Video thumbnails pad square covers to 16:9; cut them back to a square.
                "postprocessor_args": {
                    "thumbnailsconvertor+ffmpeg_o": ["-vf", "crop='min(iw,ih)':'min(iw,ih)'"]
                },
            }
            with yt_dlp.YoutubeDL(options) as ydl:
                ydl.extract_info(track.url)
            mp3, cover = Path(tmp, "audio.mp3"), Path(tmp, "audio.jpg")
            _write_tags(mp3, track, cover.read_bytes() if cover.exists() else None)
            item.folder.mkdir(parents=True, exist_ok=True)
            # Rename into place, so a half-copied file never looks like a finished one.
            partial = item.path.with_name(f".{track.video_id}.part")
            shutil.move(mp3, partial)
            partial.replace(item.path)
        item.percent, item.status = 100, "done"


def _write_tags(path: Path, track: Track, cover: bytes | None) -> None:
    tags = ID3()
    tags.add(TIT2(text=track.title))
    tags.add(TXXX(desc=_ID_TAG, text=track.video_id))
    if track.artist:
        tags.add(TPE1(text=track.artist))
    if track.album:
        tags.add(TALB(text=track.album))
    if track.year:
        tags.add(TDRC(text=track.year))
    if track.number:
        tags.add(TRCK(text=str(track.number)))
    if cover:
        tags.add(APIC(mime="image/jpeg", type=3, desc="Cover", data=cover))
    tags.save(path)


def _read_id(path: Path) -> str | None:
    try:
        frame = ID3(path).get(f"TXXX:{_ID_TAG}")
    except ID3NoHeaderError:
        return None
    return str(frame.text[0]) if frame else None
