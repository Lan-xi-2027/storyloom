# StoryLoom Windows desktop

StoryLoom's Windows distribution is a **pure native Tk desktop application**. It does not open a browser, embed WebView, start FastAPI/uvicorn, or listen on a network port. Native widgets call the existing article, writing, prompt, image, backup, and migration services directly. The original browser and CLI workflows remain available for source users.

## Run the portable application

1. Download [`StoryLoom-0.2.0-windows-x64-portable.zip`](https://github.com/Lan-xi-2027/storyloom/releases/download/v0.2.0/StoryLoom-0.2.0-windows-x64-portable.zip).
2. Extract the ZIP and open the `StoryLoom` folder.
3. Run `StoryLoom.exe`. Python, Node, and WebView2 are not required.
4. The article library opens directly. To explore without configuration, choose **Settings → Use offline demo**.

The native window includes the article/chapter library, streaming writing with cancellation, prompt editing and export, custom style-template management, image preview/retry, provider settings, and portable backup/restore. Closing the window stops background workers and exits the process.

The application supports 64-bit Windows 10/11. Local builds are unsigned; a production publisher should sign the executable with their own certificate.

## Local data

Desktop mode changes to `%LOCALAPPDATA%\StoryLoom` before loading configuration:

- `config.toml`: provider configuration; API keys are environment-only.
- `.env`: optional user-created environment file, never included in the package.
- `data/`: articles, prompt history, images, settings, and database backups.
- `demo-data/`: isolated fictional demo data.
- `desktop.json`: only the demo launch preference.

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

The native smoke test extracts the final ZIP, launches it with a temporary `LOCALAPPDATA`, waits for the real `StoryLoom` window, closes it with `WM_CLOSE`, and checks exit code 0. It verifies that no server/browser components or user data are bundled, then exercises isolated SQLite migrations, streaming writing, three-scene prompts, export, image generation, and backup/restore.

There is no automatic updater. Extract a new portable version to a new directory; user data remains in `%LOCALAPPDATA%\StoryLoom`.
