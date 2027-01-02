# StoryLoom

**A local-first writing workbench: an article library with a rich-text editor (font colours, red marking, highlights, inline images) and autosave, AI continuation and rewriting, a tool-calling creative agent that both edits your writing and renders illustrations, character profiles extracted from your own articles (appearance and outfit kept apart), an image-prompt workshop with positive, negative, and style fields, a local image deployment assistant that recommends models for your PC and connects ComfyUI, LOFTER draft import and publishing, deep interface theming, and a phone companion over your local Wi-Fi (no image generation on the phone). It produces English prompts with optional Chinese references, can use your style templates, and can use a local or API image backend. No accounts, no telemetry.**

[简体中文](README.zh-CN.md) · MIT License · Python 3.10+ · FastAPI + SQLite + native HTML/CSS/JS

> **v3.0.0 — LOFTER, autosave, appearance field, themes, and the phone companion.** A new **LOFTER** page signs in through your own browser, imports drafts into the library and publishes through the text composer; the editor saves automatically; character profiles gain a separate **Appearance** field; the **Appearance** page themes 42 colour tokens with static or animated backgrounds and frosted glass; and **Mobile sync** serves a token-protected phone app to the same Wi-Fi (no image generation on the phone). The desktop app opens no port unless you start Mobile sync; use it only on a network you trust.

![StoryLoom 1.0 rich-text article editor](docs/screenshot.png)

![StoryLoom 2.0 local image deployment assistant](docs/screenshot-localgen.png)

## Features

- **Article library and rich-text editor:** create, search, read, edit, and organize chapters; single or batch import pasted text, Markdown, TXT, and DOCX/DOCM without extra packages. The desktop editor supports font colours, one-click red marking, highlights, bold/italic/underline, clear formatting, find and replace, inline images from local files or the image library, word/character/image counts, font zoom and unsaved-change protection.
- **Autosave (desktop, new in 3.0):** edits are written to the database about 0.9 s after typing pauses, at most 5 s of continuous typing, and when switching article or page or closing the window. Untitled drafts are created on first save; a failure is reported in the status bar without a dialog and the text stays in the editor.
- **AI writing:** continue or rewrite with streaming output and cancellation through OpenAI-compatible or Anthropic APIs; bring character profiles in by selection or `@name`.
- **Creative agent:** a tool-calling assistant page in both the desktop and web app. It reads, searches, creates and edits articles and chapters, creates or updates character profiles and relationships, turns a passage into illustration prompts, and renders them through the configured image backend. It can also inspect this computer's hardware, recommend and download local image models, and connect and test a ComfyUI backend. Successful edits refresh the affected desktop pages automatically. Conversations persist, and each step shows live tool-call cards and generated image thumbnails. Works with tool-calling OpenAI-compatible or Anthropic models, plus a deterministic offline demo chain.
- **Character profiles:** extract detailed dossiers (age, gender, **appearance — face, hair, eyes, build, apparent age and demeanour, never clothing**, outfit setting, personality, background, relationships, catchphrases, speech style and more) from one article or a batch of selected articles (or all of them) with the configured LLM, edit them by hand, and reference them during writing. Appearance and outfit are separate tabs and separate prompt sections in the prompt workshop and the creative agent.
- **LOFTER integration (desktop, new in 3.0):** a **LOFTER** page drives your own Edge/Chrome through Playwright (persistent profile in the data directory; no password is stored and no verification is bypassed). It reads the draft box and imports selected drafts into the article library (idempotent via `platform_links`, batch selection with per-item progress), and publishes an article through the text composer in one of three modes — pre-fill only (recommended), save as draft, or auto-publish with result verification. Limits and warnings are shown before confirming; images are never uploaded to LOFTER and appear as `[图片]` placeholders. Long-form articles and long-series chapters are not automated; diagnostics (`latest.json`, redacted, no cookies or tokens) are written to the data directory.
- **Theme engine and Appearance page (desktop, new in 3.0):** 42 independent colour tokens with per-element pickers, hex input and single/restore-all, six presets (including a starry night theme), backgrounds (solid, two-colour gradient with angle, local image, and animated aurora / flow / stardust with speed and pause), a frosted-glass switch and strength, live preview and persistence in the data directory. Tk has no per-widget alpha, so glass blends panel colours sampled from the background; the wallpaper shows through the shell margin and the preview.
- **Phone companion over the local network (new in 3.0):** a **Mobile sync** page starts and stops a LAN server (uvicorn in a background thread, default port 8787 with automatic port fallback), shows the LAN addresses, pairing token and QR code (copyable when `qrcode`/Pillow are missing) and explains Wi-Fi, firewall, AP-isolation and security requirements. A phone on the same Wi-Fi pairs by scanning the code and opens a responsive phone app: article library, reading and plain-text editing with autosave, streaming AI writing, the AI assistant with tool calling, character profiles (appearance/outfit tabs, AI extraction, AI organise/merge, AI costume setting with up to six reference photos), the relationship network, the prompt workshop (prompts only), style templates, AI provider settings and LOFTER. Both sides share one database; changes refresh on the desktop immediately. **The phone has no image generation, local image, image library, setup wizard or backup**; the phone assistant hides and refuses the six image/local-image tools and forces `create_image=false` in the prompt workshop.
- **AI costume setting (服装设定):** the desktop character page can determine a character's costume setting from uploaded reference images and optional web research. Add up to six images, choose whether the AI may search the web for costume references, add a free-form requirement, then preview and edit the generated structured outfit (overall style, head, top, bottom, footwear, accessories, colours and materials) and apply it: one click fills the outfit field and saves the character profile. The queries and snippets used can be viewed in the dialog; failed lookups are skipped and provider errors are reported in plain language.
- **Relationship network:** a new desktop and web page renders characters as an interactive graph of labeled relationships; add, edit or delete edges by hand, or let AI map them from the stored character profiles (AI edges refresh on each run, manual edges stay).
- **AI organize characters:** one action reviews the whole roster for duplicate profiles and proposes merges (for example 阿绫 into 乐正绫, 天依 into 洛天依) with reasons; you confirm before anything changes. The prompts keep different people apart (乐正绫 vs 洛天依; 蓝晞, 蓝晓 and 蓝汐 stay separate), and optionally look up simple nickname facts online (can be turned off).
- **Quick provider setup (desktop):** local (Ollama, LM Studio, llama.cpp) and commercial (OpenAI, DeepSeek, Moonshot, OpenRouter, SiliconFlow, DashScope, Zhipu, Anthropic) presets, one-click model-list fetch, and DPAPI-encrypted key storage.
- **Prompt workshop:** generate multiple visual scenes in one request as long, professional prompt bundles grounded in the passage (composition, camera, character appearance and outfit, setting, lighting, colour and style), with character profiles injected for consistency; strict JSON validation and one automatic repair attempt.
- **Editable three-part prompts:** positive, negative, and style fields; weighted-tag preservation, deduplication, and non-destructive length warnings.
- **Bilingual workflow:** English prompts are authoritative and are the only prompt text sent to image generation; Chinese references can be hidden or omitted from exports.
- **Style presets:** six generic built-in styles (including **Warm Lamplight Night**, cozy lamplit anime interiors at night) plus user-defined YAML/JSON templates.
- **Image backends:** prompt-only mode, ComfyUI, A1111-compatible services (including Forge and SD.Next), and OpenAI-compatible image APIs; automatic detection of a running local ComfyUI/A1111; queued jobs, retry, and metadata history.
- **Local image deployment assistant (desktop, new in 2.0):** a **Local image** page takes a PC from no setup to a working ComfyUI backend in four steps: check GPU/VRAM/RAM/CPU/disk; recommend the best model this computer can run from seven verified built-in checkpoints and list the other options with reasons; download 4–17 GB in the background with resume, hf-mirror and local-proxy fallback, progress/speed/ETA, cancellation, SHA-256 verification and always-available manual links; discover local ComfyUI installs, start the service, write the checkpoint and workflow settings, then run checks and render a test image. Only catalog model ids and discovered ComfyUI installs are accepted — never arbitrary URLs, paths or commands.
- **Portable backups:** a ZIP containing the SQLite database, images, and sanitized configuration; staged validation and automatic restore points.
- **Offline demo:** fictional sample data and deterministic local fake providers; no API key or external request is needed.
- **No front-end build chain:** no Node dependencies, CDN, hosted fonts, account system, analytics, or update checks.
- **Native desktop polish:** every character-profile tab scrolls, pages build on first use, list queries skip article bodies, streamed text or graph redraws are batched, and the editor toolbar reflows to the window width so the Tk app stays responsive.

## 30-second quick start

### Windows desktop app (no Python required)

Download and extract [`StoryLoom-3.0.0-windows-x64-portable.zip`](https://github.com/Lan-xi-2027/storyloom/releases/download/v3.0.0/StoryLoom-3.0.0-windows-x64-portable.zip), then run `StoryLoom.exe` inside the extracted `StoryLoom` folder. Keep that folder together. The article library opens directly; choose **Settings → Use offline demo** for a no-key tour, or pick a provider preset, fetch its models, and store your key once. To generate images locally, open **Local image** in the sidebar to check your hardware, pick a model, download it and connect ComfyUI. To use your phone, open **Mobile sync**, click Start and scan the QR code. Closing the native window stops background workers and exits.

This Windows 10/11 x64 portable application uses native Tk controls: no browser, WebView2 or Node, and no HTTP server or listening port unless you start **Mobile sync** (off by default; the phone app has no image generation). Configuration, articles, character profiles, and images live in `%LOCALAPPDATA%\StoryLoom`; the separate `demo-data` directory never overwrites the normal workspace. API keys entered in Settings are encrypted with Windows DPAPI for the current user in `%LOCALAPPDATA%\StoryLoom\credentials.json`, never in `config.toml` or backups. See [`docs/DESKTOP.md`](docs/DESKTOP.md) for usage, source builds, and packaging. Unsigned builds can trigger SmartScreen; only run software from a source you trust.

### Try the offline demo from source

```bash
git clone https://github.com/Lan-xi-2027/storyloom.git
cd storyloom
uv sync
uv run storyloom demo
```

Open <http://127.0.0.1:8765>. The demo generates writing, prompts, and clearly marked SVG placeholder images entirely locally.

### pip

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
python -m pip install -e .
storyloom demo
```

DOCX/DOCM imports work out of the box; legacy `.doc` files must be saved as `.docx` first.

### One-command scripts

```text
Windows:       scripts\start.bat demo
macOS/Linux:   sh scripts/start.sh demo
```

The scripts create `.venv` when absent, install the project, start it, and open the browser on Windows. The Unix script starts the app; open the printed local URL yourself.

### Use a real provider

Run `storyloom` without `demo`. With no configuration, the first-run wizard asks for your interface language, LLM endpoint and model, and optional image backend. Test the LLM connection before saving. Alternatively:

```bash
cp config.example.toml config.toml
# Edit config.toml and set base_url and model.
export STORYLOOM_LLM_API_KEY='your-key'  # Use the appropriate command on Windows.
storyloom
```

Never put the key itself in `config.toml` or `extra_headers`.

## Configuration

Configuration is discovered in this order:

1. `STORYLOOM_CONFIG` environment variable (explicit file path)
2. `./config.toml`
3. `~/.config/storyloom/config.toml`
4. No file: open the `/setup` wizard

`.env` in the current directory is loaded for environment variables. Real `config.toml`, `.env`, and `data/` are gitignored. Secrets are referenced only by `api_key_env`.

```toml
[app]
host = "127.0.0.1"
port = 8765
language = "auto" # auto | zh-CN | en-US
data_dir = "./data"

[llm]
provider = "openai_compatible"
preset = "custom"
base_url = "http://127.0.0.1:1234"
chat_path = "/v1/chat/completions"
model = "your-selected-model" # No default model is imposed.
api_key_env = "STORYLOOM_LLM_API_KEY"

[image]
provider = "none" # none | comfyui | a1111 | openai
```

See [`config.example.toml`](config.example.toml) for all options, comments, and image workflow bindings. Invalid values produce field-specific errors rather than a bare traceback.

### LLM backend compatibility

| Preset / provider | Typical base URL | Notes |
|---|---|---|
| OpenAI | `https://api.openai.com` | Select or enter a model available to your account. |
| Moonshot | `https://api.moonshot.cn` | OpenAI-compatible chat endpoint. |
| DeepSeek | `https://api.deepseek.com` | OpenAI-compatible chat endpoint. |
| OpenRouter | `https://openrouter.ai/api` | OpenAI-compatible endpoint; model availability varies. |
| SiliconFlow | `https://api.siliconflow.cn` | OpenAI-compatible endpoint; model availability varies. |
| Alibaba DashScope | `https://dashscope.aliyuncs.com/compatible-mode` | OpenAI-compatible compatible-mode endpoint. |
| Zhipu GLM | `https://open.bigmodel.cn/api/paas/v4` | OpenAI-compatible; chat path `/chat/completions`. |
| Ollama | `http://127.0.0.1:11434` | Enable/use its OpenAI-compatible endpoint. |
| llama.cpp | `http://127.0.0.1:8080` | Use the server's compatible endpoint. |
| LM Studio | `http://127.0.0.1:1234` | Use the local server's compatible endpoint. |
| Custom OpenAI-compatible | User-defined | Set `base_url`, `chat_path`, optional `auth_header`, and non-secret `extra_headers`. |
| Anthropic | `https://api.anthropic.com` | Uses the Messages API and `x-api-key`. |

A custom OpenAI-compatible local proxy sometimes called **XiaoYi Work** can be documented as a custom endpoint by changing `base_url` and `chat_path`. **This is only a generic compatibility example, not an official integration, endorsement, default backend, or bundled component.** No private proxy address or port is shipped.

Only configured provider endpoints receive content, and only when you explicitly test, generate, or request a connection. Preset URLs do not cause background requests.

### Image backends

| Provider | Connectivity check | Generation |
|---|---|---|
| `none` | Always available | Prompts only by default; with `auto_detect` (on by default) a running local ComfyUI/A1111 is detected and used automatically. |
| ComfyUI | `GET /system_stats` | `POST /prompt`, poll `/history/{id}`, download through `/view`. |
| A1111 | `GET /sdapi/v1/options` | `POST /sdapi/v1/txt2img`; also intended for compatible Forge/SD.Next APIs. |
| `openai` | `GET /v1/models` | `POST /v1/images/generations`; works with local or hosted OpenAI-compatible image APIs. |

ComfyUI accepts **your existing workflow as-is** — you do not need to rebuild one for StoryLoom. Both the normal UI-format JSON saved from the ComfyUI editor (`nodes`/`links`) and API-format JSON work. Prompt, negative prompt, seed and size are detected automatically from common nodes (`KSampler`, `CLIPTextEncode`, `EmptyLatentImage`, Flux `BasicGuider`/`SamplerCustomAdvanced`, ...). Leave `model` blank to use the first checkpoint installed on the server, or name a checkpoint explicitly. The included `presets/workflows/sdxl_txt2img.json` is only a ready-to-run generic template:

```toml
[image]
provider = "comfyui"
base_url = "http://127.0.0.1:8188"
api_prefix = "" # Set "api" only if your server uses that prefix.
workflow = "D:/ComfyUI/workflows/my-workflow.json" # UI or API format both work.
model = "" # Blank = auto-match a local checkpoint; or enter a checkpoint name.
# bindings = {} # Normally unnecessary; auto-detection handles standard nodes.
```

Auto-detection follows the sampler's `positive`/`negative` links to the text nodes, and Flux-style workflows without a negative prompt are not forced to bind one. A placeholder checkpoint such as `YOUR_MODEL.safetensors` is replaced by an installed checkpoint (`/models/checkpoints` or the node definition list). A1111 accepts `model` as a checkpoint override (`override_settings`); the OpenAI-compatible backend reads an optional `STORYLOOM_IMAGE_API_KEY` environment variable. A1111 steps, CFG, sampler, seed, and dimensions are configurable. Supported aspect presets are 1024×1024, 832×1216, and 1216×832.

In the desktop app, **Settings → Image service** lets you enter the backend URL, browse for a workflow JSON, set the model (optional), toggle **Auto-detect a local image backend**, and run **Test image backend** on its own. When the backend is `none` and `auto_detect = true`, StoryLoom probes `127.0.0.1:8188` (ComfyUI) and `127.0.0.1:7860` (A1111/Forge/SD.Next) at startup and before generating an image, enables the first reachable backend, and writes it back to `config.toml`; set `auto_detect = false` to keep image generation off.

### Local image deployment assistant (new in 2.0)

The desktop sidebar adds a **Local image** page that follows a fixed four-step flow:

1. **Hardware check:** reads the GPU name, VRAM, RAM, CPU and free disk space of the target drive. When a local ComfyUI is already running, its `/system_stats` calibrates VRAM and RAM.
2. **Recommendation:** evaluates all seven verified built-in checkpoints (great / runs / not enough VRAM or RAM / not enough disk / CPU-only) and recommends the highest-quality model this computer can run — for example 8 GB VRAM → Animagine XL 4.0 Opt, 12 GB → FLUX.1 schnell, 16 GB → FLUX.1 dev — while listing the other models and why they do not fit.
3. **Download:** one click downloads into the local ComfyUI `models/checkpoints` folder (or `data_dir/models/checkpoints` when no ComfyUI is installed), with progress, speed and ETA, cancellation that keeps the `.part` file for resuming, an automatic restart when a server ignores `Range`, and a final size + SHA-256 verification. **Open download page** and **Copy link** remain available as manual fallbacks, and you can choose another destination folder.
4. **Connect and debug:** discovers local ComfyUI installs (portable and desktop), starts the service, selects the checkpoint and workflow, saves the backend to `config.toml`, then checks config, service, workflow bindings and checkpoint availability and renders a test image with a thumbnail.

| Model | File | VRAM (min / recommended) | RAM (min / recommended) | Download | License |
|---|---|---|---|---|---|
| Stable Diffusion 1.5 | `v1-5-pruned-emaonly.safetensors` | 4 / 6 GB | 8 / 12 GB | 4.3 GB | CreativeML OpenRAIL-M |
| SDXL Base 1.0 | `sd_xl_base_1.0.safetensors` | 6 / 8 GB | 16 / 24 GB | 6.9 GB | OpenRAIL++-M |
| Animagine XL 4.0 Opt | `animagine-xl-4.0-opt.safetensors` | 6 / 8 GB | 16 / 24 GB | 6.9 GB | OpenRAIL++-M |
| Illustrious-XL v1.1 | `Illustrious-XL-v1.1.safetensors` | 6 / 8 GB | 16 / 24 GB | 6.9 GB | SDXL license |
| SD 3.5 Large FP8 | `sd3.5_large_fp8_scaled.safetensors` | 12 / 16 GB | 24 / 32 GB | 14.9 GB | Stability AI Community License |
| FLUX.1 schnell FP8 | `flux1-schnell-fp8.safetensors` | 12 / 16 GB | 24 / 32 GB | 17.2 GB | Apache-2.0 |
| FLUX.1 dev FP8 | `flux1-dev-fp8.safetensors` | 16 / 24 GB | 32 / 48 GB | 17.2 GB | FLUX.1 [dev] Non-Commercial License |

Download sources are tried in order: Hugging Face direct, the same path on hf-mirror.com, then local proxy candidates read from Windows proxy/PAC settings. Only catalog model ids are accepted, no caller-supplied URL is ever used, and a `.part` file is never treated as installed.

The creative agent can run the same workflow with `inspect_local_image_environment`, `download_local_image_model`, `setup_local_image_backend` and `test_local_image_generation` (inspect → start download → poll status → connect → test). Connecting writes the desktop configuration; an offline demo workspace never saves real settings.

### LOFTER integration (new in 3.0)

The **LOFTER** page opens LOFTER's official login page in your own Edge/Chrome through Playwright (a persistent browser profile kept in the data directory). Login detection combines several page and login-endpoint signals; no password is stored and no verification is bypassed.

- **Draft import:** lists the draft box (title, update time, kind, word count), lets you select several drafts and imports them into the article library with per-item progress. Already imported drafts are skipped idempotently via `platform_links`.
- **Publishing:** choose an article, chapter, title (50-character limit), tags and mode — pre-fill only (recommended: the app fills the title, body and tags and you confirm in the browser), save as draft, or auto-publish with result verification. Long-form articles and long-series chapters are not automated; images are never uploaded to the LOFTER host and appear as `[图片]` placeholders, and auto/draft modes are blocked when the article contains images unless placeholders are explicitly allowed.
- **Diagnostics:** on failure a redacted `latest.json` (no cookies or tokens) is written under the data directory. The browser profile holds your login session and is excluded from portable backups.

LOFTER has no public API; its login page and draft box can change at any time, so some steps are heuristic. If a step fails on first real use, open the diagnostics folder and share `latest.json`.

### Phone companion (new in 3.0)

The **Mobile sync** page owns the switch and pairing. The server is off by default; clicking **Start mobile sync** starts a LAN server (uvicorn in a background thread, default port 8787, automatically trying the next ports when busy) and shows the phone addresses, the pairing token and a QR code. Scan it with the phone camera to open the phone app. The token lives in `data/mobile_sync.json` (excluded from portable backups), is required by every API request, and regenerating it disconnects paired phones immediately.

The phone browser loads a build-free single-page app (no CDN, no external links): article library, reading and plain-text editing with autosave (rich-text is rendered read-only), streaming AI writing, the AI assistant with tool calling and article context, character profiles (appearance and outfit tabs, AI extraction including batch, AI organise/merge, AI costume setting from up to six reference photos with an optional web search), the relationship network, the prompt workshop (prompt-only, no image button), style templates, AI provider settings (the key is never returned — only a fixed masked hint and a configured flag), LOFTER (login is started on the computer) and pairing/connection info. Phone and desktop share the same database and AI configuration; changes refresh on the desktop immediately.

**Not available on the phone:** image generation, local image, the image library, the setup wizard and portable backup. The phone assistant hides and refuses the image/local-image tools (`generate_images`, `list_images`, and the four local-image tools), and the prompt workshop forces `create_image=false` on the server as well.

Security boundary: the mobile app accepts only private/loopback clients (public addresses get 403 even with a valid token) and, apart from `GET /api/mobile/ping` and the static page, requires the pairing token (`X-StoryLoom-Token` header or `?token=` query, constant-time compared). LAN traffic is plain HTTP — enable it only on a trusted Wi-Fi. Router AP isolation or a guest network blocks phone-to-computer access, and Windows Firewall may ask on first start (allow private networks). See [`docs/MOBILE.md`](docs/MOBILE.md) for details.

### Appearance customisation (new in 3.0)

The **Appearance** page exposes 42 independent colour tokens, six presets, backgrounds (solid, two-colour gradient with angle, a local image, and animated aurora / flow / stardust with speed and pause), and a frosted-glass switch with strength. Everything previews live and is saved per workspace (normal and demo data separately); restore-default reverts all tokens.

## Prompt workshop

1. Paste an article, chapter, or scene and choose a style template.
2. Choose the scene count and aspect ratio. Enable image generation only if a backend is configured.
3. The LLM returns scene JSON containing source quotes, English prompt fields, Chinese references, and notes.
4. Edit any field. The assembled positive prompt is `style_en + positive_en`, deduplicated without removing `(tag:1.2)` weights.
5. Copy individual fields or export the batch as JSON, CSV, or TXT. Select English-only export when needed.
6. Send a scene to the image queue and inspect its seed, backend, model, duration, and errors in the image library.

Length warnings are advisory; prompts are never silently truncated. Chinese references are not sent to image backends.

## Creative agent

Open **Creative agent** in the desktop or web app, optionally pick an article to keep as context, and describe what you want in natural language — for example "write the next scene for this chapter" or "make two illustrations for this passage". The agent runs a tool-calling loop with your configured model:

- **Writing tools:** search, list and read articles; create or update an article; add or update a chapter. Read tools are always available; write tools change the library only when your request implies it, and the agent reports what changed.
- **Character tools:** list character profiles, read the relationship network, and list style templates so names and details stay consistent.
- **Image tools:** `draft_image_prompts` turns a passage into the bilingual prompt items used by the prompt workshop; `generate_images` sends selected items to the configured ComfyUI/A1111 backend and stores the results in the image library. Without an image backend the agent still delivers the prompts and explains why nothing was rendered; `list_images` looks up recent results.
- **Local image tools:** `inspect_local_image_environment` checks hardware and recommends a model; `download_local_image_model` starts, follows or cancels a background model download; `setup_local_image_backend` connects and saves the ComfyUI backend once the model is installed; `test_local_image_generation` checks the pipeline and renders a test image.
- **Other tools:** `web_search` fetches short public snippets only when the model decides it needs online facts.

Each turn streams text and tool events over SSE (`delta`, `tool_call`, `tool_result`, `error`, `cancelled`, `done`). Conversations are saved locally, so you can reopen earlier sessions and see every tool call and its result, including generated image thumbnails. Models must support function calling (OpenAI-compatible `tools`, or Anthropic Messages API tools). In offline demo mode, asking to illustrate an article runs a deterministic chain: list articles → read → choose a style → draft two prompts → render two local SVG images → summarize.

Agent API: `GET/POST /api/agent/sessions`, `GET/DELETE /api/agent/sessions/{id}`, and `POST /api/agent/sessions/{id}/messages` (server-sent events). Tool calls execute against the same local services as the rest of the app; nothing beyond your configured LLM, configured image backend, or an explicit `web_search` call sends data out.

## Data, privacy, and security

- All articles, prompt runs, jobs, settings, generated images, database migrations, and backups stay under `data_dir` (default `./data`).
- StoryLoom has no telemetry, usage statistics, account system, tracking pixels, or automatic update checks.
- **Only APIs you explicitly configure can receive the text you submit to them.** The demo uses no external API.
- The browser/CLI app binds to `127.0.0.1` by default and has no login; binding to another address displays warnings. The desktop app opens no port by default; starting **Mobile sync** exposes it on the local network with private-client filtering and a pairing token, without image generation or backup endpoints, over plain HTTP on a network you trust.
- API keys are never included in browser settings responses, example configuration, provider errors, or generated backup configuration. In the desktop app, keys entered in Settings are stored DPAPI-encrypted for the current Windows user in `%LOCALAPPDATA%\StoryLoom\credentials.json`. Do not put them in source files, screenshots, issue reports, or shell history shared with others.
- Markdown raw HTML is disabled by escaping; image and archive paths are traversal-checked; import and archive sizes are limited.
- Back up before testing pre-release migrations. Migration and restore operations preserve database snapshots under `data/backups/`.

See [`SECURITY.md`](SECURITY.md) for reporting and exposure guidance.

## CLI and diagnostics

```bash
storyloom          # Start and open http://127.0.0.1:8765
storyloom doctor   # Python, port, data write access, LLM and image connectivity
storyloom demo     # Fictional data and local fake providers; no key needed
```

`doctor` does not print API keys or provider response bodies. A connection check can fail with a readable authentication, missing endpoint/model, rate-limit, timeout, or connection error.

## Development

```bash
uv sync --extra dev
uv run ruff check src tests
uv run ruff format --check src tests
uv run pytest
uv run python -m build
```

Tests use local fake HTTP transports/servers, not real paid APIs. The suite enforces at least 70% total Python coverage; core prompt assembly, generation, and database paths are covered directly. CI runs Ubuntu and Windows on Python 3.10 and 3.12.

Contributions are welcome: see [`CONTRIBUTING.md`](CONTRIBUTING.md). Adding a generic style preset is the easiest first contribution. Please follow the [Code of Conduct](CODE_OF_CONDUCT.md) and [keep a changelog](CHANGELOG.md).

## FAQ

**Does the app work without a key?**  
Yes. `storyloom demo` provides the complete local demo flow. Real AI writing and model-based image generation require your own compatible services.

**Is Ollama or ComfyUI bundled?**  
No runtime is bundled and no weights are shipped; StoryLoom remains a client for services you install yourself. Since 2.0 the Local image page includes a verified catalog of seven open models that you can download into your own ComfyUI install on request, and it can start and connect a ComfyUI you already have.

**Why is there no default model name?**  
Model availability differs by provider and account. Presets provide only endpoint defaults; choose or type the model yourself.

**Where is my data?**  
Under the configured `data_dir`, normally `./data`. It is excluded from Git. Full backups are explicit user actions.

**Can I use it on a LAN?**  
The desktop app can serve the phone companion on your local Wi-Fi through **Mobile sync** (private addresses plus a pairing token, off by default, no image generation or backup on the phone). The browser/CLI app stays local by default; exposing it on a LAN is at your own risk and needs trusted networking plus firewall/reverse-proxy controls. Never enable Mobile sync on public Wi-Fi — it is plain HTTP.

**Why English prompts with Chinese references?**  
Many image backends perform predictably with English tag-style prompts. The Chinese fields aid review but are never sent to the image backend.

## Roadmap

Future candidates (not promises): richer chapter organization, provider capabilities, accessibility checks, a desktop installer, and optional code signing. Docker remains optional.

## License

MIT — see [`LICENSE`](LICENSE). Copyright (c) 2026 **Lan-xi-2027**. Forks should replace the author and repository URLs with their own identity before publishing.
