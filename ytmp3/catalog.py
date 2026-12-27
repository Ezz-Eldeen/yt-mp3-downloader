"""Turn what the user typed (links, song names, an artist) into concrete tracks."""

from __future__ import annotations

import difflib
import re
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from urllib.parse import urlparse

import yt_dlp
from ytmusicapi import YTMusic

from .ytdlp import base_options, error_text

LOOKUP_THREADS = 8


@dataclass(frozen=True)
class Track:
    video_id: str
    title: str
    artist: str = ""
    album: str = ""
    year: str = ""
    number: int | None = None

    @property
    def label(self) -> str:
        return f"{self.artist} - {self.title}" if self.artist else self.title

    @property
    def url(self) -> str:
        return f"https://www.youtube.com/watch?v={self.video_id}"


@dataclass
class Resolution:
    """What one line of input turned into.

    Either `tracks` is filled, or `error` says why not. When a search found
    something that does not look like what was asked for, the results are in
    `candidates` so a person or a model can decide.
    """

    query: str
    tracks: list[Track] = field(default_factory=list)
    error: str = ""
    candidates: list[Track] = field(default_factory=list)


@dataclass
class Discography:
    artist: str
    tracks: list[Track]
    skipped: list[str]  # live versions, remixes and so on that were left out
    unavailable: list[str]
    other_artists: list[str]  # other artists the name could have meant


class CatalogError(Exception):
    pass


# --- text matching ---------------------------------------------------------

_NOISE = {"by", "the", "a", "ft", "feat", "featuring", "official", "audio", "video", "song", "lyrics"}


def _tokens(text: str) -> list[str]:
    text = unicodedata.normalize("NFKD", text.casefold())
    text = "".join(c for c in text if not unicodedata.combining(c) and c not in "'’`")
    words = re.findall(r"\w+", text)
    return [w for w in words if w not in _NOISE] or words


def _similarity(wanted: str, found: str) -> float | None:
    """Share of the wanted words present in `found`, tolerating small typos.

    None means the two are in different scripts (YouTube Music often lists
    Arabic or Japanese songs under romanised titles), so they can't be compared.
    """
    want, have = _tokens(wanted), _tokens(found)
    if not want or not have:
        return 0.0
    if {w.isascii() for w in want}.isdisjoint({h.isascii() for h in have}):
        return None
    hits = sum(bool(difflib.get_close_matches(w, have, n=1, cutoff=0.8)) for w in want)
    return hits / len(want)


def _match_score(query: str, track: Track) -> float | None:
    """How well a track fits a query, from 0 to 1. None if it can't be judged."""
    parts = re.split(r"\s+[-–—]\s+", query, maxsplit=1)
    if len(parts) == 1:
        return _similarity(query, f"{track.artist} {track.title}")
    # "Artist - Title" or "Title - Artist": both halves have to fit.
    scores = []
    for artist, title in (parts, parts[::-1]):
        halves = [_similarity(artist, track.artist), _similarity(title, track.title)]
        known = [h for h in halves if h is not None]
        scores.append(min(known) if known else None)
    known = [s for s in scores if s is not None]
    return max(known) if known else None


GOOD_MATCH = 0.6


def pick_match(query: str, results: list[Track]) -> Track | None:
    """The best result, or None if nothing resembles the query."""
    best, best_score = None, 0.0
    for track in results:
        score = _match_score(query, track)
        if score is None:
            score = GOOD_MATCH  # different script: trust YouTube's own ranking
        if score > best_score:
            best, best_score = track, score
    return best if best_score >= GOOD_MATCH else None


# --- YouTube Music ---------------------------------------------------------

_local = threading.local()


def _music() -> YTMusic:
    if not hasattr(_local, "client"):
        _local.client = YTMusic()
    return _local.client


def _get_album(browse_id: str, attempts: int = 3) -> dict:
    """A big discography is dozens of requests; one hiccup shouldn't sink them all."""
    for attempt in range(1, attempts + 1):
        try:
            return _music().get_album(browse_id)
        except Exception:
            if attempt == attempts:
                raise
            time.sleep(attempt)
    raise AssertionError("unreachable")


def _names(artists: list[dict] | None) -> str:
    return ", ".join(a["name"] for a in artists or [] if a.get("name"))


def search_songs(query: str, limit: int = 5) -> list[Track]:
    results = _music().search(query, filter="songs", limit=limit)
    return [
        Track(
            video_id=r["videoId"],
            title=r["title"],
            artist=_names(r.get("artists")),
            album=(r.get("album") or {}).get("name") or "",
            year=r.get("year") or "",
        )
        for r in results
        if r.get("videoId")
    ][:limit]


_VERSION_WORDS = r"live|remix(?:es)?|rmx|mix|demos?|acoustic|instrumental|karaoke|session|rehearsal|commentary"
# Only in brackets or after a dash, so "Live Forever" is not mistaken for a live version.
_ALTERNATE_TRACK = re.compile(
    rf"[(\[][^)\]]*\b(?:{_VERSION_WORDS})\b|\s[-–—]\s.*\b(?:{_VERSION_WORDS})\b", re.I
)
_ALTERNATE_ALBUM = re.compile(
    rf"{_ALTERNATE_TRACK.pattern}|\blive (?:at|in|from)\b|\s(?<!to )live$|\b(?:remix(?:es)?|rmx|remixed)\b", re.I
)
_REISSUE = re.compile(
    r"\s*[(\[][^)\]]*\bremaster(?:ed)?\b[^)\]]*[)\]]|\s+[-–—]\s+.*\bremaster(?:ed)?\b.*$", re.I
)


def is_alternate(title: str, album: str = "") -> bool:
    return bool(_ALTERNATE_TRACK.search(title) or _ALTERNATE_ALBUM.search(album))


def song_key(title: str) -> str:
    """Same key for the same song, ignoring remaster notes and punctuation."""
    title = _REISSUE.sub("", title)
    title = re.sub(r"\s*[(\[](?:feat|ft)\b[^)\]]*[)\]]", "", title, flags=re.I)
    return " ".join(_tokens(title))


def find_artist(name: str) -> tuple[str, list[str]]:
    """Channel id of the artist called `name`, plus the names of other matches."""
    found = [r for r in _music().search(name, filter="artists") if r.get("browseId")]
    ranked = sorted(found, key=lambda r: song_key(r["artist"]) != song_key(name))
    for r in ranked[:3]:
        score = _similarity(name, r["artist"])
        if score is None or score >= GOOD_MATCH:
            return r["browseId"], [o["artist"] for o in found if o is not r][:4]
    hint = ", ".join(r["artist"] for r in found[:5])
    raise CatalogError(f"No artist called {name!r} on YouTube Music." + (f" Closest: {hint}" if hint else ""))


def artist_songs(
    name: str,
    albums: list[str] | None = None,
    include_singles: bool = True,
    include_alternates: bool = False,
) -> Discography:
    """Every song an artist has on YouTube Music, each one once.

    `name` may also be a YouTube Music channel id. `albums` limits the result
    to albums with those titles.
    """
    if re.fullmatch(r"UC[\w-]{22}", name):
        channel, others = name, []
    else:
        channel, others = find_artist(name)
    try:
        page = _music().get_artist(channel)
    except KeyError as e:
        raise CatalogError(f"{name!r} is not a music artist page") from e

    def releases(section: str) -> list[dict]:
        shelf = page.get(section) or {}
        items = shelf.get("results") or []
        if shelf.get("browseId") and shelf.get("params"):
            items = _music().get_artist_albums(shelf["browseId"], shelf["params"], limit=None) or items
        # Oldest first, so a song is filed under its original album, not a reissue.
        return sorted(items, key=lambda r: str(r.get("year") or "9999"))

    wanted = releases("albums") + (releases("singles") if include_singles or albums else [])
    if albums:
        available = [r["title"] for r in wanted]
        chosen = []
        for album in albums:
            exact = [r for r in wanted if song_key(r["title"]) == song_key(album)]
            hits = exact[:1] or [r for r in wanted if song_key(album) in song_key(r["title"])][:1]
            if not hits:
                raise CatalogError(f"{page['name']} has no album {album!r}. Available: {', '.join(available)}")
            chosen += hits
        wanted = chosen
        include_alternates = True  # asked for by name: take the album as it is

    with ThreadPoolExecutor(LOOKUP_THREADS) as pool:
        details = list(pool.map(lambda r: _get_album(r["browseId"]), wanted))

    result = Discography(page["name"], [], [], [], others)
    seen: set[str] = set()
    for album in details:
        for number, t in enumerate(album["tracks"], 1):
            if not t.get("videoId") or t.get("isAvailable") is False:
                result.unavailable.append(f"{t['title']} ({album['title']})")
                continue
            if not include_alternates and is_alternate(t["title"], album["title"]):
                result.skipped.append(f"{t['title']} ({album['title']})")
                continue
            key = song_key(t["title"])
            if not albums and key in seen:
                continue
            seen.add(key)
            result.tracks.append(
                Track(
                    video_id=t["videoId"],
                    title=t["title"],
                    artist=_names(t.get("artists")) or page["name"],
                    album=album["title"],
                    year=str(album.get("year") or ""),
                    number=t.get("trackNumber") or number,
                )
            )
    return result


# --- links -----------------------------------------------------------------

_BARE_LINK = re.compile(r"^(?:[\w-]+\.)?(?:youtube\.com|youtu\.be)/", re.I)
_VIDEO_JUNK = re.compile(
    r"\s*[(\[][^)\]]*\b(?:official|lyrics?|audio|visuali[sz]er|music video|hd|hq|4k)\b[^)\]]*[)\]]", re.I
)


def as_link(text: str) -> str | None:
    """The text as a URL, or None if it isn't one."""
    if _BARE_LINK.match(text):
        text = "https://" + text
    return text if re.match(r"https?://", text, re.I) else None


def _track_from_video(info: dict) -> Track:
    title = info.get("track") or ""
    artist = ", ".join(info.get("artists") or []) or info.get("artist") or ""
    if not (title and artist):
        title = _VIDEO_JUNK.sub("", info.get("title") or "").strip() or info["id"]
        artist = re.sub(r"\s+- Topic$", "", info.get("channel") or info.get("uploader") or "")
        if " - " in title:  # the usual "Artist - Song (Official Video)"
            artist, title = (part.strip() for part in title.split(" - ", 1))
    return Track(info["id"], title, artist, info.get("album") or "", str(info.get("release_year") or ""))


def _videos(entry: dict):
    if entry.get("entries") is not None:
        for child in entry["entries"]:
            if child:
                yield from _videos(child)
    elif entry.get("title") not in ("[Private video]", "[Deleted video]"):
        yield entry


def tracks_from_link(link: str) -> list[Track]:
    """Tracks behind a video, playlist, album or channel link."""
    url = urlparse(link)
    host = (url.hostname or "").lower()
    if host != "youtu.be" and host != "youtube.com" and not host.endswith(".youtube.com"):
        raise CatalogError("Not a YouTube link")
    artist_page = re.match(r"/channel/(UC[\w-]{22})", url.path)
    if host == "music.youtube.com" and artist_page:
        return artist_songs(artist_page[1]).tracks
    # A video opened from inside a playlist means that one video.
    options = base_options() | {"extract_flat": "in_playlist", "noplaylist": True}
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(link, download=False)
    except yt_dlp.utils.DownloadError as e:
        raise CatalogError(error_text(e)) from e
    tracks = [_track_from_video(v) for v in _videos(info)]
    if not tracks:
        raise CatalogError("No videos found behind this link")
    return tracks


# --- the front door --------------------------------------------------------


def split_lines(text: str) -> list[str]:
    """Items from pasted text, one per line, without list bullets or numbering."""
    lines = (re.sub(r"^\s*(?:[-*•]|\d{1,3}[.)])\s+", "", line).strip() for line in text.splitlines())
    return [line for line in lines if line]


def resolve(query: str) -> Resolution:
    """Resolve one link or song name. Problems are reported, never raised."""
    query = query.strip()
    try:
        if link := as_link(query):
            return Resolution(query, tracks_from_link(link))
        results = search_songs(query)
    except CatalogError as e:
        return Resolution(query, error=str(e))
    except Exception as e:  # network trouble, or YouTube changed its format
        return Resolution(query, error=f"Lookup failed: {e or type(e).__name__}")
    if match := pick_match(query, results):
        return Resolution(query, [match])
    if results:
        return Resolution(query, error="No confident match", candidates=results)
    return Resolution(query, error="Nothing found")


def resolve_all(queries: list[str]) -> list[Resolution]:
    with ThreadPoolExecutor(LOOKUP_THREADS) as pool:
        return list(pool.map(resolve, queries))
