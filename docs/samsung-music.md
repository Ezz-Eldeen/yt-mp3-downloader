# Moving music to a Samsung phone, with playlists

How to put downloaded songs on a Samsung phone so that Samsung Music shows the albums
properly and can import a playlist. The commands are for Linux with GNOME's `gio`.

**This works:** in December 2026 a user imported a 101-song playlist this way, with the
songs and the `.m3u` on the SD card, and the albums showed up correctly. The fallbacks
(internal storage, `.smpl`) come from the sources at the end and haven't been tried here.

## The short version

1. Set the album artist on every song and write an `.m3u` playlist with relative paths.
2. Copy the songs, then the `.m3u`, to `Music` on the phone's SD card.
3. The user imports it: Samsung Music > **⋮ > Settings > Manage playlists > Import playlists**.

## 1. Tags and playlist

Run this from the repository folder, with the music folder and the artist's folder in it:

```bash
.venv/bin/python - ~/Music/yt-mp3 Paramore <<'EOF'
import sys
from pathlib import Path
from mutagen.id3 import TPE2
from mutagen.mp3 import MP3

music, name = Path(sys.argv[1]).expanduser().resolve(), sys.argv[2]
songs = []
for path in (music / name).rglob("*.mp3"):
    mp3 = MP3(path)
    tags = mp3.tags
    tags["TPE2"] = TPE2(text=name)  # album artist
    tags.save(path)
    order = str(tags.get("TDRC", "")), str(tags.get("TALB", "")), int(str(tags.get("TRCK", 0)))
    label = f"{tags.get('TPE1', name)} - {tags.get('TIT2', path.stem)}"
    songs.append((order, f"#EXTINF:{round(mp3.info.length)},{label}", path.relative_to(music.parent).as_posix()))
lines = ["#EXTM3U"]
for _, info, path in sorted(songs):
    lines += [info, path]
playlist = music.parent / f"{name}.m3u"
playlist.write_text("\n".join(lines) + "\n", encoding="utf-8")
print(len(songs), "songs in", playlist)
EOF
```

- **Album artist (`TPE2`):** the downloader doesn't set it. Without it, an album whose
  songs have different guests can be split into several albums.
- **Songs saved with `get`** have no album tag, so they may be grouped under an album
  named after their folder.

## 2. Copy to the phone

The phone must be unlocked, with **File transfer** chosen in its USB notification.

```bash
gio mount -l | grep -o 'mtp://[^ ]*' | sort -u     # the phone's address
PHONE="mtp://.../SD card/Music"                    # or ".../Internal storage/Music"
gio info -f "$PHONE" | grep free                   # is there room?
cd ~/Music
find yt-mp3 -type d | sort | while IFS= read -r d; do gio mkdir "$PHONE/$d"; done
find yt-mp3 -name '*.mp3' | sort | while IFS= read -r f; do gio copy "$f" "$PHONE/$f" </dev/null || echo "FAILED $f"; done
gio copy Paramore.m3u "$PHONE/Paramore.m3u"
```

- `gio copy` has no recursive option, and it overwrites existing files without asking.
- Copy one file at a time: MTP doesn't do parallel transfers. Run it in the background.
- `</dev/null` stops `gio` from swallowing the rest of the file list.
- `adb` isn't needed.

Before removing anything from the computer, read the songs back and compare them (about
75 seconds for 1.1 GB):

```bash
find yt-mp3 -name '*.mp3' | sort | while IFS= read -r f; do gio cat "$PHONE/$f" </dev/null | cmp - "$f" || echo "BAD $f"; done
```

If the user asked to *move* the songs, use `gio trash` rather than `rm`. The downloader
skips only songs it finds on the computer, so it will download moved ones again.

## 3. Import in Samsung Music

Tell the user the menu path above and how many songs to expect. If the playlist isn't
listed, wait a minute for the phone to scan the card, or restart it. If it still isn't,
one Samsung forum answer says the file must be in `Music` on the internal storage. The
paths inside must then be full ones (see below).

## Playlist formats

- **`.m3u`, relative paths (use this, it works):** plain UTF-8 text. Paths are relative to the
  playlist's own folder, so keep it next to the music folder on the same storage.
- **`.m3u8`:** a user reported that it doesn't import.
- **`.smpl`:** Samsung Music's own export format, which is JSON. Use it as a fallback. It
  needs full paths: `/storage/emulated/0/Music/...` for internal storage or
  `/storage/XXXX-XXXX/Music/...` for an SD card. MTP doesn't show the card's `XXXX-XXXX`
  id. To get it, ask the user to export any playlist with a song from the card and read
  that file.

  ```json
  {"name": "Paramore", "recentlyPlayedDate": 0, "sortBy": 4, "version": 1, "members": [
    {"artist": "Paramore", "info": "/storage/XXXX-XXXX/Music/song.mp3", "order": 0, "title": "Song", "type": 65537}
  ]}
  ```

Without any file, the user can select songs in Samsung Music and add them to a new playlist.

## Sources

- [Samsung: importing and exporting playlists](https://www.samsung.com/au/support/apps-services/import-export-playlist-samsung-music/)
- [A hand-made `.m3u` with relative paths, imported successfully](https://obscureproblemsandgotchas.com/ramblings/make-a-playlist-for-samsung-music/)
- [Smpl-Editor: the `.smpl` structure](https://github.com/Mins0o/Smpl-Editor)
