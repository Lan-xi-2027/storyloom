# StoryLoom Windows desktop

StoryLoom's Windows distribution is a **native Tk desktop application**. It does not open a browser, embed WebView, or listen on a network port by default. Native widgets call the existing article, writing, prompt, image, backup, and migration services directly. The only embedded HTTP server is the optional **Mobile sync** companion (FastAPI/uvicorn), and it starts only after you click **Start mobile sync** on its page. The original browser and CLI workflows remain available for source users.

## Run the portable application

1. Download [`StoryLoom-3.0.0-windows-x64-portable.zip`](https://github.com/Lan-xi-2027/storyloom/releases/download/v3.0.0/StoryLoom-3.0.0-windows-x64-portable.zip).
2. Extract the ZIP and open the `StoryLoom` folder.
3. Run `StoryLoom.exe`. Python, Node, and WebView2 are not required.
4. The article library opens directly. To explore without configuration, choose **Settings → Use offline demo**.

The native window includes the article/chapter library with a **rich-text editor** (font colours, one-click red marking, highlights, bold/italic/underline, clear formatting, find and replace, inline images from local files or the image library, word/character/image counts, font zoom, unsaved-change protection and **autosave** — about 0.9 s after typing pauses, at most 5 s of continuous typing, and when switching article/page or closing the window), streaming writing with cancellation, a creative-agent page (persistent tool-calling conversations that read and edit articles, consult character profiles and relationships, generate illustration prompts, render images, and inspect/download/connect local image models), a **LOFTER** page (sign in through your own browser, import drafts into the library, publish through the text composer), a **Local image** page (hardware check, model recommendation, background downloads, ComfyUI discovery/startup/setup and test-image generation), a **Mobile sync** page (LAN phone companion), an **Appearance** page (per-token colours, presets, static/animated backgrounds, frosted glass), a character-profile workspace (extract from articles, edit dossiers with separate **Appearance** and **Outfit** tabs, reference them by selection or `@name` while writing, let AI propose merges for duplicate profiles, and generate a costume setting from reference images plus optional web research), a relationship-network page (interactive graph, manual edges, AI-mapped relationships), prompt editing and export, custom style-template management, image preview/retry, provider settings with local/commercial presets and model-list fetch, and portable backup/restore. Closing the window stops the phone server, the LOFTER browser worker and other background workers, and exits the process.

## LOFTER (new in 3.0)

The **LOFTER** page uses Playwright to drive a local Edge/Chrome with a persistent profile kept in the data directory, so you log in yourself on LOFTER's official page (no password is stored, no verification is bypassed). It reads the draft box and imports selected drafts into the article library (idempotent via `platform_links`), and publishes an article through the text composer in pre-fill-only, save-as-draft or auto-publish mode. Only `#publish=text` is automated; long-form articles/chapters are rejected with an explanation. Images are never uploaded to the LOFTER host and appear as `[图片]`; auto/draft modes are blocked when the article contains images unless placeholders are allowed. Redacted diagnostics (`latest.json`, no cookies or tokens) are written under the data directory.

## Mobile sync (new in 3.0)

The **Mobile sync** page starts and stops the LAN server, shows LAN addresses, the pairing token and a QR code, and explains Wi-Fi/firewall/AP-isolation requirements. The server is off by default (`data/mobile_sync.json` stores port, bind address, token and last enabled state; it is excluded from portable backups). If you leave it enabled, it starts again with the desktop. The phone app is reachable only from private/loopback addresses and needs the pairing token for every API call except `GET /api/mobile/ping` and the static page; it has no image generation, image library, setup or backup endpoints, and the phone assistant hides/refuses the image and local-image tools. The connection is plain HTTP, so use it only on a trusted network. See [`MOBILE.md`](MOBILE.md).

## Appearance (new in 3.0)

The **Appearance** page customises 42 colour tokens, six presets, solid/gradient/image/animated backgrounds (aurora, flow, stardust) and frosted-glass panels, with live preview; settings persist per workspace (normal and demo). Tk has no per-widget transparency: glass blends panel colours sampled from the background, while the wallpaper is directly visible in the shell margin and the preview.

## Local image deployment assistant

The **Local image** page in the sidebar runs four steps:

1. **Hardware check:** GPU name, VRAM, RAM, CPU and free disk space. A running ComfyUI's `/system_stats` refines VRAM and RAM.
2. **Recommendation:** ranks the seven built-in checkpoints by fit for this machine and marks the best runnable one; each row shows VRAM requirement, size, status, license and a manual download link/page.
3. **Download:** background download into the active ComfyUI `models\checkpoints` folder (or `%LOCALAPPDATA%\StoryLoom\data\models\checkpoints`), with resume, mirror and local-proxy fallback, progress/speed/ETA, cancel, and SHA-256 verification. The page can also open the download page or copy the link for manual downloading, and lets you choose another models folder.
4. **Connect and debug:** `Detect service`, `Start ComfyUI` and `Connect and test` discover local portable/desktop installations, start the service, write provider/model/workflow to `config.toml`, and run the config/service/workflow/checkpoint checks plus a test generation.

The bundled catalog (`storyloom/resources/models.json`) is the only source of download URLs and SHA-256 digests. Only these model ids and discovered ComfyUI installations are used; the agent tools never accept arbitrary URLs, paths or commands. Download proxy candidates are read from Windows Internet settings (`ProxyServer` / PAC origin) — Hugging Face direct first, then hf-mirror.com, then local proxies. The desktop app stays offline until you explicitly start a download or connect ComfyUI.

Article formatting is stored as portable inline markup in the article content (for example `<span style="color:#d24747">…</span>`, `<b>…</b>` and `![alt](images/articles/….png)`); plain text remains plain, and AI features always read the text without markup. Inserted pictures live in `data/images/articles/` and are included in full backups. If an image file is missing, the editor shows its Markdown reference as readable text instead of dropping it.

The application supports 64-bit Windows 10/11. Local builds are unsigned; a production publisher should sign the executable with their own certificate.

## Local data

Desktop mode changes to `%LOCALAPPDATA%\StoryLoom` before loading configuration:

- `config.toml`: provider configuration; it never contains the API key value.
- `credentials.json`: API keys entered in Settings, encrypted with Windows DPAPI for the current Windows user; never included in backups.
- `.env`: optional user-created environment file, never included in the package.
- `data/`: articles, prompt history, images (including article pictures in `images/articles/`), settings, theme, and database backups.
- `data/mobile_sync.json`: mobile-sync port, bind address, pairing token and last enabled state; excluded from portable backups.
- `data/lofter/` (browser profile and diagnostics): LOFTER login session (sensitive, excluded from backups) and redacted `latest.json` diagnostics.
- `demo-data/`: isolated fictional demo data.
- `desktop.json`: only the demo launch preference.

If no key is stored in `credentials.json`, the desktop app still reads the environment variable named by `llm.api_key_env` like the browser and CLI modes do.

Moving or renaming the extracted application directory does not move this data. Use **Settings → Export full backup** before transferring a workspace. The normal browser CLI retains its existing working-directory and `~/.config/storyloom` discovery behavior.

## Source desktop mode

```powershell
uv sync --extra desktop
uv run storyloom-desktop --demo
```

Omit `--demo` for the normal configuration. An explicit configuration can be supplied with `--config path\to\config.toml`. Demo arguments use an isolated workspace.

## Reproducible local build

On Windows with Python 3.10+ and Tk included:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e '.[dev,windows-build]'
.venv\Scripts\python scripts/build_windows.py
.venv\Scripts\python scripts/smoke_native_windows.py
```

The build script uses PyInstaller in `--onedir --windowed` mode. It includes SQL migrations, packaged styles/workflows, the local model catalog (`resources/models.json`), the phone app static files (`storyloom/mobile/static`), FastAPI/uvicorn/Starlette (for the optional Mobile sync server), `qrcode`, and the Playwright browser driver (for LOFTER), while excluding pywebview and the legacy `web/` browser frontend. It embeds the original application icon/version information, project license, and dependency notices, then writes a ZIP in `dist/desktop`. Build output is gitignored.

The native smoke test extracts the final ZIP, launches it with a temporary `LOCALAPPDATA`, waits for the real `StoryLoom` window, closes it with `WM_CLOSE`, and checks exit code 0. It verifies that the phone static assets are bundled, that no WebView, legacy web frontend, user database or `mobile_sync.json` is bundled, then exercises isolated SQLite migrations, streaming writing, three-scene prompts, an agent illustration turn, export, image generation, backup/restore, character extraction, relationship mapping, profile merging, and the relationship-network CRUD.

There is no automatic updater. Extract a new portable version to a new directory; user data remains in `%LOCALAPPDATA%\StoryLoom`.
