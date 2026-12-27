# Guide for AI agents

This program downloads music from YouTube as tagged MP3 files. This guide is for
**using** it on the user's behalf. To change the code, see the last section.

If you have the `ytmp3` MCP tools (`download_songs`, `download_artist`, ...), use those;
they carry their own instructions. Otherwise run the commands below from this folder.
On Windows the program is `.venv\Scripts\ytmp3` instead of `.venv/bin/ytmp3`.
If it is missing, follow "Install" in README.md first.

## Which command

| The user wants | Run |
| --- | --- |
| Specific songs or YouTube links | `.venv/bin/ytmp3 get "Artist - Title" "https://youtu.be/..." --json` |
| A list, or a playlist you make up from a mood or theme | Write one `Artist - Title` per line to a file, then `.venv/bin/ytmp3 get --file songs.txt --folder "Playlist name" --json` |
| Everything by an artist or band | `.venv/bin/ytmp3 artist "Name" --json` |
| One album | `.venv/bin/ytmp3 artist "Name" --album "Album" --json` |
| To see an artist's songs first | `.venv/bin/ytmp3 artist "Name" --list` |
| To choose between versions of a song | `.venv/bin/ytmp3 search "words" --json` |

For an artist's songs, always use `artist`. Don't list them from memory: you will miss
some and invent others.

Options for `artist`: `--no-singles` for albums only, `--alternates` to include live
versions, remixes and demos. Don't open the window (`ytmp3` with no arguments); it
waits for a person.

## Running it

- `get` and `artist` return only when every download is done. A whole catalogue takes
  many minutes, so run it in the background or with a long timeout.
- Songs already on disk are skipped. If a run is cut short, run the same command again.
- Files go to the folder the user chose in the window, by default `~/Music/yt-mp3`.
  Only pass `--output DIR` if the user asks for another place.

## Reading the result

With `--json`, the result is one object printed at the end:

- `downloaded`, `already_had`, `failed`, `folder`: what happened and where the files are.
- `failures`: songs that were found but didn't download, each with an `error`.
- `not_found` (`get` only): entries that were **not** downloaded because no result clearly
  matched. If one of the `candidates` is right, run `get` with its `url`. If none is, tell
  the user. Don't guess.

Exit code 0 means everything was saved, 1 means something failed or wasn't found (the
rest was still saved), 2 means the command was wrong.

Tell the user how many songs were saved, where, and which ones are missing.

## When it goes wrong

- Many downloads fail at once: YouTube has probably changed. Run the update command in
  README.md under "Updating", then retry.
- "Confirm you're not a bot", or an age-restricted video: this needs the user's browser
  login. Ask them first, then set `YTMP3_COOKIES_FROM_BROWSER=firefox` (or `chrome`).
- The artist is the wrong one: use their YouTube Music channel id (`UC...`) as the name.

## Moving songs to a phone

To copy songs to a Samsung phone, keep albums together or import a playlist into Samsung
Music, follow [docs/samsung-music.md](docs/samsung-music.md). It has the commands and file
formats, so you don't need to search the web.

## Changing the code

`catalog.py` finds songs, `downloader.py` saves them, and `gui.py`, `cli.py` and
`mcp_server.py` are thin layers over those two. Nothing may print to stdout while the MCP
server runs. Run the tests with `env -u PYTHONPATH .venv/bin/pytest`.
