# yt-mp3-downloader

Downloads music from YouTube as tagged MP3 files with cover art. Use it yourself
through a small window, or let an AI model drive it: "make me a 90s trip-hop
playlist", "get every Radiohead song".

## Install

Do this once on each computer. You need Git, Python 3.10 or newer, and ffmpeg.

**Linux** (Debian or Ubuntu)

```bash
sudo apt install git ffmpeg python3-venv python3-tk
git clone https://github.com/Ezz-Eldeen/yt-mp3-downloader.git
cd yt-mp3-downloader
python3 -m venv .venv
.venv/bin/pip install -e .
```

**Windows** (PowerShell; open a new window after the `winget` lines)

```powershell
winget install Git.Git
winget install Python.Python.3.12
winget install Gyan.FFmpeg
```
```powershell
git clone https://github.com/Ezz-Eldeen/yt-mp3-downloader.git
cd yt-mp3-downloader
py -m venv .venv
.venv\Scripts\pip install -e .
```

**macOS:** `brew install git ffmpeg python python-tk`, then the Linux steps from `git clone` on.

> **On Windows**, wherever this page says `.venv/bin/ytmp3` or `.venv/bin/pip`, type
> `.venv\Scripts\ytmp3` or `.venv\Scripts\pip`.

## The window

To download straight from a YouTube link, no AI involved:

```bash
.venv/bin/ytmp3
```

Paste links (videos, playlists, albums, channels) or song names, one per line, and
press Download. If a name has no convincing match it is not downloaded; the row shows
the closest result and a double-click accepts it.

A link to a video that is open inside a playlist (`watch?v=…&list=…`) downloads just
that video. For the whole playlist use its own link (`playlist?list=…`).

## Updating

If downloads start failing, YouTube has probably changed something and yt-dlp needs an
update. This updates yt-dlp and everything else the program uses:

```bash
cd yt-mp3-downloader
.venv/bin/pip install -U --upgrade-strategy eager -e .
```

To get a newer version of this program as well, run `git pull` first. Then restart the
window, and any AI session that uses it. Your music and settings are not touched.

If an update leaves things broken, delete the `.venv` folder and repeat the install steps.

## With an AI model

The program is an [MCP](https://modelcontextprotocol.io) server. The model does the
understanding and the program does the finding and downloading, so there is no API key
to set up here.

**Claude Code, in this folder:** already configured by `.mcp.json`. Start `claude` and
approve the `ytmp3` server.

**Claude Code, everywhere:**

```bash
claude mcp add --scope user ytmp3 -- "$PWD/.venv/bin/ytmp3" mcp
```

**Claude Code on Windows:** `.mcp.json` holds the Linux and macOS path, so add the server
yourself. The first line is for this folder, the second for everywhere else:

```powershell
claude mcp add ytmp3 -- "$PWD\.venv\Scripts\ytmp3.exe" mcp
claude mcp add --scope user ytmp3 -- "$PWD\.venv\Scripts\ytmp3.exe" mcp
```

**Other MCP clients:** run the command `/full/path/to/.venv/bin/ytmp3` with the argument `mcp`.

| Tool | What it does |
| --- | --- |
| `download_songs` | Downloads a list of `Artist - Title` entries or links, optionally into a playlist folder |
| `download_artist` | Everything by an artist, or chosen albums, each song once, in album folders |
| `download_status`, `cancel_download` | Follow or stop a download |
| `search_songs` | Look up songs when a match is unclear |

Downloads stop when the AI session ends. Ask again and it continues with what's missing.

## Command line

For scripts, and for AI agents that have a shell but no MCP. Those agents find their
instructions in [AGENTS.md](AGENTS.md), which most coding agents read by themselves; for
others, tell them to read it. Add `--json` for machine-readable output.

```bash
ytmp3 get "Portishead - Glory Box" "https://youtu.be/..."
ytmp3 get --file songs.txt --folder "Road trip"
ytmp3 artist "Portishead" --list      # look first
ytmp3 artist "Portishead" --album Dummy
ytmp3 search "glory box"
```

## Good to know

- Music goes to `~/Music/yt-mp3` unless you change it in the window. The AI tools and
  the command line use the same setting.
- An artist's songs come from their YouTube Music discography. Live versions, remixes
  and demos are left out unless asked for.
- If downloads start failing, see [Updating](#updating).
- If YouTube asks to "confirm you're not a bot", or a video is age-restricted, set
  `YTMP3_COOKIES_FROM_BROWSER=firefox` (or `chrome`) to use your browser's login.
- Only download music you have the right to. YouTube's terms restrict downloading.

## Tests

```bash
.venv/bin/pip install -e ".[dev]"
env -u PYTHONPATH .venv/bin/pytest   # clearing PYTHONPATH keeps ROS's pytest plugins out
```
