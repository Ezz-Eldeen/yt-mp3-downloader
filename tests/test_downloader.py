import subprocess
import threading
from pathlib import Path

import pytest
import yt_dlp
from mutagen.id3 import ID3

from ytmp3.catalog import Track
from ytmp3.downloader import Downloader, safe_name


@pytest.fixture
def fake_youtube(monkeypatch):
    """Replaces the network part of yt-dlp with a second of silence."""

    class FakeYDL:
        def __init__(self, options):
            self.options = options

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def extract_info(self, url):
            if "bad" in url:
                raise yt_dlp.utils.DownloadError("ERROR: [youtube] bad: Video unavailable")
            out = self.options["outtmpl"].replace("%(ext)s", "mp3")
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc", "-t", "1", out], check=True)
            for hook in self.options["progress_hooks"]:
                hook({"status": "finished", "total_bytes": 1, "downloaded_bytes": 1})

    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)


def run(tmp_path, tracks, **kwargs):
    job = Downloader(tmp_path).submit(tracks, **kwargs)
    assert job.wait(30)
    return job


def test_saves_tagged_files_by_album(tmp_path, fake_youtube):
    job = run(tmp_path, [Track("a", "Song/A", "Band", "Debut", "1990", 1)], folder="Band", by_album=True)
    path = job.items[0].path
    assert path.parent == tmp_path / "Band" / "Debut" and path.name.startswith("01 Song")
    tags = ID3(path)
    assert [str(tags[k]) for k in ("TIT2", "TPE1", "TALB", "TDRC", "TRCK")] == ["Song/A", "Band", "Debut", "1990", "1"]
    assert list(path.parent.iterdir()) == [path]  # no leftovers


def test_second_run_skips_and_failures_are_reported(tmp_path, fake_youtube):
    tracks = [Track("a", "A", "Band"), Track("bad", "B", "Band"), Track("a", "A", "Band")]
    summary = run(tmp_path, tracks).summary()
    assert (summary["total"], summary["downloaded"], summary["failed"]) == (2, 1, 1)
    assert summary["failures"][0]["error"] == "Video unavailable"
    assert run(tmp_path, tracks).summary()["already_had"] == 1


def test_a_video_shared_by_an_album_and_a_single_is_filed_under_the_album(tmp_path):
    tracks = [Track("a", "Song", "Band", "Album", number=4), Track("a", "Song (Edit)", "Band", "Single", number=1)]
    items = Downloader(tmp_path, workers=0).submit(tracks, by_album=True).items
    assert [(i.folder.name, i.filename) for i in items] == [("Album", "04 Song")]


def test_different_videos_with_the_same_name_are_both_kept(tmp_path, fake_youtube):
    tracks = [Track("a", "Same", "Band"), Track("b", "Same", "Band")]
    assert run(tmp_path, tracks).count("done") == 2
    assert len(list(tmp_path.glob("*.mp3"))) == 2
    assert run(tmp_path, tracks).count("exists") == 2


def test_cancel_takes_effect_at_once_and_nothing_is_saved(tmp_path, fake_youtube):
    downloader = Downloader(tmp_path, workers=0)
    job = downloader.submit([Track("a", "A"), Track("b", "B")])
    job.cancel()
    assert job.finished and job.count("cancelled") == 2
    threading.Thread(target=downloader._work, daemon=True).start()
    after = downloader.submit([Track("c", "C")])
    assert after.wait(10) and [p.name for p in tmp_path.iterdir()] == ["C.mp3"]


@pytest.mark.parametrize("name", ["../../etc/passwd", "..", "/", "", "a/b", ".hidden", "أغنية" * 100])
def test_safe_name_is_one_component(tmp_path, name):
    safe = safe_name(name)
    assert Path(tmp_path, safe).parent == tmp_path and not safe.startswith(".")
    assert len(safe.encode()) <= 150


def test_windows_reserved_names_are_avoided():
    assert [safe_name(n) for n in ("CON", "nul.x", "Con Air")] == ["_CON", "_nul.x", "Con Air"]


def test_missing_ffmpeg_is_explained(tmp_path, monkeypatch):
    monkeypatch.setattr("ytmp3.downloader.shutil.which", lambda _: None)
    assert "ffmpeg is not installed" in run(tmp_path, [Track("a", "A")]).items[0].error
