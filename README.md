<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/brand/logo-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="assets/readme/brand/logo-light.svg">
    <img src="assets/readme/brand/logo-light.svg" width="72" height="72" alt="">
  </picture>
</p>

<h1 align="center">DiscDrive</h1>

<p align="center">A small, self-hosted drive that uses Discord as its storage backend. Browse, upload, preview, move and delete files from a Google Drive-style Material Design web UI, or use the <code>ddrive</code> command line to sync folders. Metadata lives in SQLite; the bytes live in Discord channels as chunked attachments.</p>

<p align="center">
  <a href="README.es.md">Español</a> · <a href="http://localhost:3000/api/docs">API docs</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/showcase-dark.png">
    <img src="assets/readme/showcase-light.png" width="100%" alt="DiscDrive web UI with sample files in light and dark themes">
  </picture>
</p>

## Contents

- [What it does](#what-it-does)
- [Stack](#stack)
- [Requirements](#requirements)
- [Installation](#installation)
- [Usage](#usage)
- [Configuration](#configuration)
- [How it works](#how-it-works)
- [Project layout](#project-layout)
- [Limitations and responsible use](#limitations-and-responsible-use)
- [AI notice](#ai-notice)
- [Disclaimer](#disclaimer)
- [Status](#status)
- [License](#license)

## <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/features-dark.svg"><img src="assets/readme/sections/features-light.svg" height="28" align="top" alt=""></picture> What it does

<table>
  <tr>
    <td width="50%" valign="top">
      <p>
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="assets/readme/features/files-dark.svg">
          <img src="assets/readme/features/files-light.svg" width="56" height="56" alt="">
        </picture>
        <br><b>Files</b>
      </p>
      <p>Upload, download, rename, move and delete files and folders. Virtual folder tree with recursive operations.</p>
    </td>
    <td width="50%" valign="top">
      <p>
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="assets/readme/features/browse-dark.svg">
          <img src="assets/readme/features/browse-light.svg" width="56" height="56" alt="">
        </picture>
        <br><b>Browse</b>
      </p>
      <p>Grid and list views, breadcrumbs, sorting by name, date, size or type. Responsive on phones, tablets and desktops.</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <p>
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="assets/readme/features/find-dark.svg">
          <img src="assets/readme/features/find-light.svg" width="56" height="56" alt="">
        </picture>
        <br><b>Find</b>
      </p>
      <p>Server-side search across the whole drive, with the parent path shown for each result.</p>
    </td>
    <td width="50%" valign="top">
      <p>
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="assets/readme/features/review-dark.svg">
          <img src="assets/readme/features/review-light.svg" width="56" height="56" alt="">
        </picture>
        <br><b>Review</b>
      </p>
      <p>In-browser previews for images (JPEG XL with automatic JPG fallback), video with audio-track and subtitle switching (Video.js 10 and server-side FFmpeg transcoding, with direct playback fallback), audio, PDF and text/code. HTTP range requests keep media seeking fast.</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <p>
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="assets/readme/features/organise-dark.svg">
          <img src="assets/readme/features/organise-light.svg" width="56" height="56" alt="">
        </picture>
        <br><b>Organise</b>
      </p>
      <p>Multi-select, drag and drop to move items between folders, and drop files from the desktop to upload.</p>
    </td>
    <td width="50%" valign="top">
      <p>
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="assets/readme/features/manage-dark.svg">
          <img src="assets/readme/features/manage-light.svg" width="56" height="56" alt="">
        </picture>
        <br><b>Manage</b>
      </p>
      <p>Storage statistics, per-channel usage, soft quota, upload progress and ZIP downloads of folders or selections.</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <p>
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="assets/readme/features/theme-dark.svg">
          <img src="assets/readme/features/theme-light.svg" width="56" height="56" alt="">
        </picture>
        <br><b>Theme</b>
      </p>
      <p>Material 3 light and dark palettes generated from a seed, following the device preference unless overridden.</p>
    </td>
    <td width="50%" valign="top">
      <p>
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="assets/readme/features/cli-dark.svg">
          <img src="assets/readme/features/cli-light.svg" width="56" height="56" alt="">
        </picture>
        <br><b>Command line</b>
      </p>
      <p>The <code>ddrive</code> CLI syncs folders, searches, moves and removes items over the server API with Rich progress output.</p>
    </td>
  </tr>
</table>

DiscDrive is intentionally small: one FastAPI process, one SQLite file, no
worker queue, no ORM and no frontend build step.

## <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/stack-dark.svg"><img src="assets/readme/sections/stack-light.svg" height="28" align="top" alt=""></picture> Stack

- Python 3.11+ with FastAPI and Uvicorn
- SQLite through `aiosqlite` (WAL mode), no migrations
- `httpx` for the Discord REST API and the CLI HTTP client
- Rich for CLI colors, tables and progress bars
- Vanilla HTML, CSS and ES modules
- Material 3 colour tokens generated from a seed by `tools/scheme.mjs`
  (`src/discdrive/static/tokens.css` and `palette.json`); README icons are
  generated from the same palette with `tools/make-feature-icon.mjs`
- Google Sans Flex, Material Symbols Rounded and
  [Video.js 10](https://videojs.org/) from a CDN, plus project stylesheets
- Light and dark showcase screenshots and SVG icons in `assets/readme/`
- FFmpeg/ffprobe on the server for HLS video previews (bundled in the Docker
  image; optional for local installs, which fall back to direct playback)
- `uv` for dependencies; `pytest` and `ruff` for checks

## Requirements

- Python 3.11+ and `uv`, or Docker
- A Discord server where you can create webhooks
- Optional: FFmpeg and ffprobe on the server for HLS video previews (included in the Docker image)
- No external database is required; SQLite and the encryption key are created under `DATA_DIR`

## <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/quick-start-dark.svg"><img src="assets/readme/sections/quick-start-light.svg" height="28" align="top" alt=""></picture> Installation

```bash
git clone https://github.com/Violet2Luna/DiscDrive.git
cd DiscDrive
uv sync
uv run python app.py
```

Open <http://localhost:3000>. On first run:

- If `discdrive.key` does not exist in `DATA_DIR` (`./var` by default), DiscDrive
  generates a random AES-256 encryption key with `0600` permissions and logs a
  backup reminder. **Save a copy of `discdrive.key` in a safe place** — losing
  it makes encrypted files permanently unrecoverable.
- If `discdrive.db` does not exist in `DATA_DIR`, DiscDrive creates and
  initializes the SQLite database automatically.
- If `.env` does not exist (or `DISCORD_WEBHOOKS` is empty), the web UI opens a
  first-time setup screen where you confirm the `discdrive.key` backup, enter
  your Discord webhook URL(s), optional bot token and video preview encoder,
  and save them directly to `.env` (`0600` permissions). Changes apply
  immediately with no restart needed.

If you prefer configuring manually before starting:

```bash
cp .env.example .env
# edit .env and set DISCORD_WEBHOOKS (and optionally DISCORD_BOT_TOKEN)
```

The API documentation is at <http://localhost:3000/api/docs>.

Run the checks:

```bash
uv run ruff check src tests app.py
uv run pytest
```

### <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/docker-dark.svg"><img src="assets/readme/sections/docker-light.svg" height="22" align="top" alt=""></picture> Docker

```bash
cp .env.example .env
# edit .env
docker build -t discdrive .
docker run --rm -p 3000:3000 --env-file .env -v discdrive-data:/data discdrive
```

Open <http://localhost:3000>. The database and temporary files live in the
`discdrive-data` volume, mounted at `/data` (`DATA_DIR` inside the container
is always `/data`).

### <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/systemd-dark.svg"><img src="assets/readme/sections/systemd-light.svg" height="22" align="top" alt=""></picture> systemd

A unit file is included at [`discdrive.service`](discdrive.service). It assumes
the app lives in `/opt/discdrive`, runs as a `discdrive` user and keeps data in
`/var/lib/discdrive`:

```bash
sudo useradd --system --home /opt/discdrive --shell /usr/sbin/nologin discdrive
sudo install -d -o discdrive -g discdrive /opt/discdrive /var/lib/discdrive
sudo rsync -a --exclude .venv --exclude var --exclude .env ./ /opt/discdrive/
sudo cp .env /opt/discdrive/.env
sudo chown discdrive:discdrive /opt/discdrive/.env
sudo -u discdrive uv sync --project /opt/discdrive
sudo cp discdrive.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now discdrive
```

The unit overrides `DATA_DIR` to `/var/lib/discdrive` and protects the rest of
the filesystem. If you move the app, update `WorkingDirectory`, the paths and
`ReadWritePaths`. Logs: `journalctl -u discdrive -f`.

Put a TLS reverse proxy (Caddy, nginx, Traefik) in front before exposing the
service to anything but a trusted LAN.

## Usage

### <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/cli-dark.svg"><img src="assets/readme/sections/cli-light.svg" height="22" align="top" alt=""></picture> Command line

The `ddrive` console script (and `python app.py`) talks to a running DiscDrive
server over its HTTP API. That lets it target a local or remote instance, show
live Rich progress with speed, ETA and chunk counts, and hand uploads to the
server. Start the server before using the CLI.

By default the CLI connects to `http://127.0.0.1:$PORT` (port `3000`). Set
`DISCDRIVE_URL` or pass `--server URL` for another host. When the server uses
`AUTH`, pass `--auth USER:PASSWORD` or set `DISCDRIVE_AUTH` (the CLI falls back
to `AUTH` from `.env`).

```bash
# Upload a file
ddrive up ./report.pdf /documents/report.pdf

# Upload a folder recursively (missing remote folders are created)
ddrive up ./photos /backups/photos

# Send several files at once (default 2, max 16)
ddrive up ./photos /backups/photos --jobs 4

# Download a file or a whole folder
ddrive down /documents/report.pdf ./report.pdf
ddrive down /backups/photos ./restored

# Inspect and manage the remote tree
ddrive ls /
ddrive ls -l /backups
ddrive search report
ddrive mkdir /backups/2026
ddrive mv /backups/old /backups/2026/old
ddrive rm /backups/2026/old -y
ddrive stats

# Remote server with authentication
ddrive --server https://drive.example --auth alice:secret ls /
```

Uploads show two progress phases, first the bytes sent to the server and then
the bytes Discord has confirmed, plus per-file and overall progress, speed,
ETA, chunk counts and a completion summary.

Useful flags:

| Command | Flag | Meaning |
| --- | --- | --- |
| `up`, `down` | `-j N`, `--jobs N` | Concurrent files (1-16, default 2). |
| `up` | `--no-overwrite` | Skip files that already exist remotely. |
| `up`, `down` | `--dry-run` | Print what would happen without transferring. |
| `down` | `--no-overwrite` | Skip local files that already exist. |
| `rm` | `-y`, `--yes` | Do not ask for confirmation. |
| global | `--server URL` | DiscDrive server URL (or `DISCDRIVE_URL`). |
| global | `--auth USER:PASSWORD` | HTTP Basic credentials (or `DISCDRIVE_AUTH` / `AUTH`). |
| global | `--env PATH` | Read a specific `.env` file. |

Remote paths are always absolute from the drive root (`/` is “My Drive”).
Relative local paths are resolved from the current directory. Symlinks are
skipped. Existing remote files are replaced by default.

The same commands work through the entry file, for example
`python app.py up ./photos /backups/photos`.

### <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/api-dark.svg"><img src="assets/readme/sections/api-light.svg" height="22" align="top" alt=""></picture> API

The UI uses the same JSON API that is documented at `/api/docs`:

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/health` | Health check; always available without auth. |
| `GET` | `/api/config` | Public, secret-free configuration summary. |
| `GET` | `/api/setup` | First-run setup status (`.env`, `discdrive.key`, and `discdrive.db` state). |
| `POST` | `/api/setup` | Complete first-run setup, write `.env` (`0600`), and apply settings live. Returns `409` once configured. |
| `GET` | `/api/nodes?parent_id=root` | List a folder with its path. |
| `GET` | `/api/nodes/{id}` | Get one item and its path. |
| `POST` | `/api/folders` | Create a folder. |
| `PATCH` | `/api/nodes/{id}` | Rename and/or move an item. |
| `DELETE` | `/api/nodes/{id}` | Delete an item and its contents. |
| `POST` | `/api/upload` | Multipart upload (`file`, `parent_id`, `overwrite`). |
| `GET` | `/api/files/{id}/download` | Download with range support. |
| `GET` | `/api/files/{id}/preview` | Same bytes, `inline` disposition; add `?format=jpg` for a JPEG XL-to-JPG conversion. |
| `GET` | `/api/files/{id}/media` | Prepare a video preview and return the manifest URL plus audio and subtitle tracks. |
| `GET` | `/api/files/{id}/media/{path}` | Serve generated HLS playlists, segments and WebVTT subtitle files. |
| `GET` | `/api/search?q=...` | Search by name. |
| `GET` | `/api/stats` | Drive and per-channel statistics. |
| `GET` | `/api/archive?ids=a,b` | ZIP of files and folders. |

When `AUTH` is set, every route except `/api/health` requires HTTP Basic auth.
The browser handles the credentials prompt; the CLI uses `--auth USER:PASSWORD`
or `DISCDRIVE_AUTH` (falling back to `AUTH` from `.env`).

## <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/configuration-dark.svg"><img src="assets/readme/sections/configuration-light.svg" height="28" align="top" alt=""></picture> Configuration

### <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/discord-dark.svg"><img src="assets/readme/sections/discord-light.svg" height="22" align="top" alt=""></picture> Discord setup

You need a Discord server where you can create webhooks.

1. Create one or more text channels. More channels spread the chunks and let
   uploads run in parallel.
2. In each channel: **Edit channel → Integrations → Webhooks → New Webhook**,
   then copy the webhook URL.
3. Paste the URLs into the web UI first-run setup, or put them in `.env`
   separated by commas:

   ```env
   DISCORD_WEBHOOKS=https://discord.com/api/webhooks/123/abc,https://discord.com/api/webhooks/456/def
   ```

4. **Strongly recommended:** create a bot, invite it to the server and give it
   **View Channels**, **Read Message History** and **Manage Messages** in those
   channels. Put its token in `DISCORD_BOT_TOKEN`. The bot lets DiscDrive
   refresh expired attachment URLs and delete messages when files are deleted.
   Message content intent is not needed.

Without a bot token DiscDrive still works, but Discord attachment URLs are
signed and expire, so older files may stop downloading, and deleting a file
leaves its chunks in Discord.

All settings are environment variables and can also be placed in `.env`.

| Variable | Default | Description |
| --- | --- | --- |
| `DISCORD_WEBHOOKS` | empty | **Required.** Comma-separated webhook URLs. |
| `DISCORD_BOT_TOKEN` | empty | Optional bot token for URL refresh and message deletion. |
| `DISCORD_WEBHOOK_USERNAME` | empty | Name for webhook posts (empty: the bot's name). |
| `DISCORD_WEBHOOK_AVATAR_URL` | empty | Avatar URL for webhooks (empty: the bot's avatar). |
| `DISCORD_BOT_GATEWAY` | `true` | Keep the bot online over a gateway connection. |
| `DISCORD_BOT_PRESENCE` | empty | Bot "Watching …" activity text when idle (empty: DiscDrive). |
| `DISCORD_BOT_UPLOAD_PRESENCE` | `true` | While uploads are active, show them as the bot's "Playing …" activity (count and progress) over the gateway; restore the Watching text when idle. |
| `HOST` | `0.0.0.0` | Bind address used by `app.py`. |
| `PORT` | `3000` | HTTP port. |
| `LOG_LEVEL` | `info` | `critical`, `error`, `warning`, `info`, `debug` or `trace`. |
| `DATA_DIR` | `./var` | SQLite database, encryption key (`discdrive.key`) and temporary archive directory. |
| `AUTH` | empty | Optional HTTP Basic auth as `user:password`. |
| `DISCORD_CHUNK_MB` | `20` | Chunk size in MB (1-24). `20` is the safe default; larger values only work where the server allows a bigger upload. |
| `DISCORD_UPLOADS_PER_WEBHOOK` | `2` | Chunks uploaded at the same time to each webhook (1-4). `2` measured 40-60% faster than `1`; higher values add RAM and rate-limit risk. |
| `DISCORD_UPLOAD_CONCURRENCY` | `0` | Total chunks in flight across all webhooks; `0` means automatic (webhooks × `DISCORD_UPLOADS_PER_WEBHOOK`). Each in-flight chunk uses about `DISCORD_CHUNK_MB` of RAM. |
| `DISCORD_TIMEOUT` | `120` | Discord HTTP timeout in seconds. |
| `QUOTA_GB` | `0` | Soft quota in GB; `0` means unlimited. |
| `MAX_UPLOAD_MB` | `0` | Per-file limit in MB; `0` means unlimited. |
| `ARCHIVE_MAX_MB` | `4096` | Maximum size of a ZIP generated by the web UI. |
| `MEDIA_CACHE_MB` | `2048` | Size limit for the cached HLS video previews in `DATA_DIR/media-cache`; `0` disables server-side preparation and uses direct playback. |
| `MEDIA_TIMEOUT` | `1800` | Maximum time in seconds for FFmpeg/ffprobe work on one video. |
| `MEDIA_VIDEO_ENCODER` | `libx264` | H.264 encoder for HLS previews: `libx264` (CPU) or `h264_qsv` (Intel Quick Sync). |
| `MEDIA_MAX_HEIGHT` | `1080` | Maximum height in pixels for HLS preview segments (minimum 240). |
| `MEDIA_JOBS` | `2` | FFmpeg segment jobs that may run at the same time (1-16). |
| `MEDIA_PREFETCH` | `2` | Segments prefetched ahead of playback per request (0-8). |
| `FFMPEG_BIN` | `ffmpeg` | FFmpeg binary used for HLS video previews. |
| `FFPROBE_BIN` | `ffprobe` | ffprobe binary used for inspecting media tracks. |
| `DISCORD_API` | `https://discord.com/api/v10` | API base URL, for compatible proxies. |
| `DELETE_ORPHANS` | `true` | Delete Discord messages when a file is removed; needs a bot token. |

`MEDIA_VIDEO_ENCODER` accepts only `libx264` and `h264_qsv`; any other value
stops startup with an error. Cached segments in `DATA_DIR/media-cache` keep the
encoder they were built with, so delete that folder to rebuild previews after
switching encoders.

`QUOTA_GB` and `MAX_UPLOAD_MB` are soft checks inside DiscDrive; Discord itself
does not enforce them.

## <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/how-it-works-dark.svg"><img src="assets/readme/sections/how-it-works-light.svg" height="28" align="top" alt=""></picture> How it works

1. The UI (or CLI) sends a file to the FastAPI server.
2. The server splits it into chunks (20 MB by default), encrypts each chunk and
   its attachment filename, and uploads them through your Discord webhooks. The
   browser-to-server transfer, the split/encrypt step and the server-to-Discord
   upload are separate phases: once the file reaches the server, closing or
   reloading the tab does not stop it. A single progress bar tracks those three
   phases with a 1/3, 2/3, 3/3 counter, resetting for each one, and a reloaded
   page resumes the server work.
3. SQLite stores the virtual tree and a row per chunk with its channel, message
   and attachment URL.
4. Downloads are streamed chunk by chunk from the Discord CDN and decrypted on
   the fly. HTTP ranges are mapped onto the relevant chunks, so video and audio
   seeking work.
5. For video previews, FFmpeg (when installed) re-encodes the file into cached
   HLS segments (H.264 video, AAC audio) with one separate audio rendition per
   audio track and WebVTT subtitles for text subtitle tracks. `MEDIA_VIDEO_ENCODER`
   selects `libx264` (CPU) or `h264_qsv` (Intel Quick Sync). Video.js in the
   browser switches between tracks; without FFmpeg or for unsupported files the
   UI uses direct playback, and the cache is evicted least-recently-used past
   `MEDIA_CACHE_MB`.
6. If a bot token is configured, expired signed attachment URLs are refreshed,
   Discord messages are deleted when files are removed, and the gateway
   connection keeps the bot online. While uploads run, that connection switches
   the bot to a "Playing …" activity with the active upload count and progress,
   then returns to its Watching activity when idle.

### <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/encryption-dark.svg"><img src="assets/readme/sections/encryption-light.svg" height="22" align="top" alt=""></picture> Encryption

DiscDrive encrypts file bytes and Discord attachment names before uploading
them to Discord:

- **Chunks.** Each chunk is encrypted with AES-256-CTR. The counter range is
  derived from the file's random ID and the chunk index, so chunks of the same
  file never reuse a keystream. Ciphertext has exactly the same size as the
  plaintext, and HTTP range requests decrypt only the requested byte window, so
  seeking and streaming still work.
- **Discord attachment names.** Uploaded filenames are encrypted URL-safe tokens
  ending in `.bin` (or `.pNNN.bin` for multi-chunk files), not the original
  filename.
- **Key file.** On first startup DiscDrive creates `discdrive.key` next to the
  SQLite database (`DATA_DIR`, `./var` by default). It holds a random 32-byte
  key encoded as URL-safe base64 and is created with `0600` permissions. The
  file is git-ignored. Back it up together with the database: losing
  `discdrive.key` makes existing remote chunks unrecoverable, and there is no
  key rotation or re-encryption command.
- **What is and is not hidden.** Encryption happens on the server before the
  Discord upload. Discord channels only see ciphertext chunks and opaque
  attachment names, but files still travel from the browser/CLI to the server in
  plaintext unless you use HTTPS, and SQLite metadata (file names, folders,
  sizes, timestamps) is stored unencrypted. Older plaintext chunks uploaded by
  versions before encryption was added are not supported.
- **No authentication.** AES-CTR has no integrity tag: someone able to modify
  Discord attachments could corrupt downloads, and DiscDrive does not verify
  that decrypted bytes are intact.

## <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/layout-dark.svg"><img src="assets/readme/sections/layout-light.svg" height="28" align="top" alt=""></picture> Project layout

```
app.py                    entry point for uvicorn and python app.py
assets/readme/            README screenshots and generated light/dark SVG icons
src/discdrive/
  __main__.py             python -m discdrive
  api.py                  REST endpoints
  apiclient.py            HTTP client and path helpers for the CLI
  cli.py                  Rich CLI: up/down/ls/mkdir/mv/rm/search/stats
  config.py               environment settings
  crypto.py               AES-256-CTR chunk and filename encryption
  db.py                   SQLite schema and queries
  discord.py              webhook uploads, bot refresh and deletion
  errors.py               exceptions mapped to HTTP status codes
  main.py                 FastAPI app, static files and error handlers
  media.py                FFmpeg HLS/WebVTT preparation and preview cache
  middleware.py           Basic auth and security headers
  previews.py             JPEG XL conversion
  storage.py              tree logic, chunking, streaming and ZIP archives
  utils.py                names, MIME types, ranges and formatting
  static/                 HTML shell, theme, CSS and ES-module frontend
tests/                    unit and API tests
tools/
  scheme.mjs              Material 3 colour tokens from the seed
  make-feature-icon.mjs   README icon builder (Material Symbols + M3 shapes)
  make-readme-icons.sh    regenerates all README icons
  readme-icons/           source Material Symbols Rounded glyphs
```

Archive entries use a `<folder>/<path>` layout and unique top-level names
when two selected items share a name.

## <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/limits-dark.svg"><img src="assets/readme/sections/limits-light.svg" height="28" align="top" alt=""></picture> Limitations and responsible use

- **Use HTTPS with `AUTH`.** HTTP Basic auth over plain HTTP exposes the
  password to anyone on the network path. DiscDrive does not terminate TLS
  itself; use a reverse proxy.
- **The bot token matters for long-term storage.** Signed Discord attachment
  URLs expire. Without `DISCORD_BOT_TOKEN`, old files may fail to download, and
  deleted files leave their messages behind. With `DELETE_ORPHANS=true` (the
  default) and a bot token, DiscDrive asks Discord to delete those messages.
- **Discord is not a backup target.** Discord can remove content, change rate
  limits, or terminate accounts. Keep another copy of anything important. Do not
  use DiscDrive to store illegal content or to evade Discord's terms.
- **Chunks are encrypted, not authenticated.** Chunks and Discord attachment
  names are encrypted with AES-256-CTR using `discdrive.key`, which hides their
  contents and names from the channels. The mode has no integrity tag, so
  someone who can modify channel attachments could corrupt downloads. Losing
  `discdrive.key` makes existing remote chunks unrecoverable.
- **Webhook URLs are secrets.** Anyone with a webhook URL can post to that
  channel. Treat them like passwords and do not commit `.env`.
- **The UI loads assets from CDNs.** Google Fonts, Material Symbols and
  Video.js 10 come from jsDelivr/Google Fonts. If you need an offline or
  air-gapped deployment, vendor those assets and update `static/index.html` and
  the CSP in `middleware.py`.
- **Video previews use local disk and processing power.** FFmpeg reads the
  source, encodes it to HLS in `DATA_DIR/media-cache` and deletes the source
  afterwards. The first preview of a large video can take a while, and the
  cache is limited by `MEDIA_CACHE_MB`.
- **Not an internet service.** There are no accounts, no per-user permissions
  and no audit log. Run it on a trusted LAN or behind an authenticating proxy.
- **Soft limits.** Quota and per-file limits are checked by DiscDrive, not by
  Discord. Concurrent uploads can briefly exceed the quota.
- **ZIP archives are temporary.** They are written to `DATA_DIR/tmp` and
  deleted after the response. Large selections need free local disk space and
  can take a while because every chunk is fetched from Discord.

## AI notice

This project was "vibe coded" with the help of generative AI tools (large language models / AI coding agents). The code may contain bugs, inefficiencies, or security issues. It has not been professionally audited. Review the code before running it and use it at your own risk.

## Disclaimer

This tool is provided for personal, educational, and research purposes only. The author does not condone or encourage copyright infringement, violating the Terms of Service of any website or platform, unauthorized access to systems or data, or any illegal activity. You are solely responsible for how you use this software and for complying with all applicable laws and the terms of any service you interact with. Only use it on content, accounts, and systems you own or have explicit permission to use. The software is provided "as is", without warranty of any kind, and the author accepts no liability for misuse or damages.

## Status

Personal / experimental project. No warranties. No support.

## <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/license-dark.svg"><img src="assets/readme/sections/license-light.svg" height="28" align="top" alt=""></picture> License

MIT. See [LICENSE](LICENSE). The README icons use glyphs from Material Symbols
Rounded (Apache-2.0); see
[assets/readme/LICENSE-material-symbols.txt](assets/readme/LICENSE-material-symbols.txt).
