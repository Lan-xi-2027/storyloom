# StoryLoom Windows desktop

StoryLoom's Windows distribution is a **pure native Tk desktop application**. It does not open a browser, embed WebView, start FastAPI/uvicorn, or listen on a network port. Native widgets call the existing article, writing, prompt, image, backup, and migration services directly. The original browser and CLI workflows remain available for source users.

## Run the portable application

1. Download [`StoryLoom-1.0.0-windows-x64-portable.zip`](https://github.com/Lan-xi-2027/storyloom/releases/download/v1.0.0/StoryLoom-1.0.0-windows-x64-portable.zip).
2. Extract the ZIP and open the `StoryLoom` folder.
3. Run `StoryLoom.exe`. Python, Node, and WebView2 are not required.
4. The article library opens directly. To explore without configuration, choose **Settings → Use offline demo**.

The native window includes the article/chapter library with a **rich-text editor** (font colours, one-click red marking, highlights, bold/italic/underline, clear formatting, find and replace, inline images from local files or the image library, word/character/image counts, font zoom and unsaved-change protection), streaming writing with cancellation, a creative-agent page (persistent tool-calling conversations that read and edit articles, consult character profiles and relationships, generate illustration prompts, and render images), a character-profile workspace (extract from articles, edit dossiers, reference them by selection or `@name` while writing, let AI propose merges for duplicate profiles, and generate a costume setting from reference images plus optional web research), a relationship-network page (interactive graph, manual edges, AI-mapped relationships), prompt editing and export, custom style-template management, image preview/retry, provider settings with local/commercial presets and model-list fetch, and portable backup/restore. Closing the window stops background workers and exits the process.

Article formatting is stored as portable inline markup in the article content (for example `<span style="color:#d24747">…</span>`, `<b>…</b>` and `![alt](images/articles/….png)`); plain text remains plain, and AI features always read the text without markup. Inserted pictures live in `data/images/articles/` and are included in full backups. If an image file is missing, the editor shows its Markdown reference as readable text instead of dropping it.

The application supports 64-bit Windows 10/11. Local builds are unsigned; a production publisher should sign the executable with their own certificate.

## Local data

Desktop mode changes to `%LOCALAPPDATA%\StoryLoom` before loading configuration:

- `config.toml`: provider configuration; it never contains the API key value.
- `credentials.json`: API keys entered in Settings, encrypted with Windows DPAPI for the current Windows user; never included in backups.
- `.env`: optional user-created environment file, never included in the package.
- `data/`: articles, prompt history, images (including article pictures in `images/articles/`), settings, and database backups.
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

The build script uses PyInstaller in `--onedir --windowed` mode. It includes SQL migrations and packaged styles/workflows, but explicitly excludes FastAPI, uvicorn, Starlette, pywebview, and browser assets. It embeds the original application icon/version information, project license, and dependency notices, then writes a ZIP in `dist/desktop`. Build output is gitignored.

The native smoke test extracts the final ZIP, launches it with a temporary `LOCALAPPDATA`, waits for the real `StoryLoom` window, closes it with `WM_CLOSE`, and checks exit code 0. It verifies that no server/browser components or user data are bundled, then exercises isolated SQLite migrations, streaming writing, three-scene prompts, an agent illustration turn, export, image generation, backup/restore, character extraction, relationship mapping, profile merging, and the relationship-network CRUD.

There is no automatic updater. Extract a new portable version to a new directory; user data remains in `%LOCALAPPDATA%\StoryLoom`.
