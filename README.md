# StoryLoom

**A local-first writing workbench: an article library with a rich-text editor (font colours, red marking, highlights and inline images), AI continuation and rewriting, a tool-calling creative agent that both edits your writing and renders illustrations, character profiles extracted from your own articles, and an image-prompt workshop with positive, negative, and style fields. It produces English prompts with optional Chinese references, can use your style templates, and can optionally send them to a local image backend. Single-machine, single-user, no accounts, no telemetry.**

[简体中文](README.zh-CN.md) · MIT License · Python 3.10+ · FastAPI + SQLite + native HTML/CSS/JS

> **v1.0.0 — first stable release.** Review the security notes before exposing the app to a network. The default bind address is `127.0.0.1`.

![StoryLoom 1.0 rich-text article editor](docs/screenshot.png)

## Features

- **Article library and rich-text editor:** create, search, read, edit, and organize chapters; single or batch import pasted text, Markdown, TXT, and DOCX/DOCM without extra packages. The desktop editor supports font colours, one-click red marking, highlights, bold/italic/underline, clear formatting, find and replace, inline images from local files or the image library, word/character/image counts, font zoom and unsaved-change protection.
- **AI writing:** continue or rewrite with streaming output and cancellation through OpenAI-compatible or Anthropic APIs; bring character profiles in by selection or `@name`.
- **Creative agent:** a tool-calling assistant page in both the desktop and web app. It reads, searches, creates and edits articles and chapters, creates or updates character profiles and relationships, turns a passage into illustration prompts, and renders them through the configured image backend. Successful edits refresh the affected desktop pages automatically. Conversations persist, and each step shows live tool-call cards and generated image thumbnails. Works with tool-calling OpenAI-compatible or Anthropic models, plus a deterministic offline demo chain.
- **Character profiles:** extract detailed dossiers (age, gender, appearance, outfit setting, personality, background, relationships, catchphrases, speech style and more) from one article or a batch of selected articles (or all of them) with the configured LLM, edit them by hand, and reference them during writing.
- **AI costume setting (服装设定):** the desktop character page can determine a character's costume setting from uploaded reference images and optional web research. Add up to six images, choose whether the AI may search the web for costume references, add a free-form requirement, then preview and edit the generated structured outfit (overall style, head, top, bottom, footwear, accessories, colours and materials) and apply it: one click fills the outfit field and saves the character profile. The queries and snippets used can be viewed in the dialog; failed lookups are skipped and provider errors are reported in plain language.
- **Relationship network:** a new desktop and web page renders characters as an interactive graph of labeled relationships; add, edit or delete edges by hand, or let AI map them from the stored character profiles (AI edges refresh on each run, manual edges stay).
- **AI organize characters:** one action reviews the whole roster for duplicate profiles and proposes merges (for example 阿绫 into 乐正绫, 天依 into 洛天依) with reasons; you confirm before anything changes. The prompts keep different people apart (乐正绫 vs 洛天依; 蓝晞, 蓝晓 and 蓝汐 stay separate), and optionally look up simple nickname facts online (can be turned off).
- **Quick provider setup (desktop):** local (Ollama, LM Studio, llama.cpp) and commercial (OpenAI, DeepSeek, Moonshot, OpenRouter, SiliconFlow, DashScope, Zhipu, Anthropic) presets, one-click model-list fetch, and DPAPI-encrypted key storage.
- **Prompt workshop:** generate multiple visual scenes in one request as long, professional prompt bundles grounded in the passage (composition, camera, character appearance and outfit, setting, lighting, colour and style), with character profiles injected for consistency; strict JSON validation and one automatic repair attempt.
- **Editable three-part prompts:** positive, negative, and style fields; weighted-tag preservation, deduplication, and non-destructive length warnings.
- **Bilingual workflow:** English prompts are authoritative and are the only prompt text sent to image generation; Chinese references can be hidden or omitted from exports.
- **Style presets:** six generic built-in styles (including **Warm Lamplight Night**, cozy lamplit anime interiors at night) plus user-defined YAML/JSON templates.
- **Image backends:** prompt-only mode, ComfyUI, A1111-compatible services (including Forge and SD.Next), and OpenAI-compatible image APIs; automatic detection of a running local ComfyUI/A1111; queued jobs, retry, and metadata history.
- **Portable backups:** a ZIP containing the SQLite database, images, and sanitized configuration; staged validation and automatic restore points.
- **Offline demo:** fictional sample data and deterministic local fake providers; no API key or external request is needed.
- **No front-end build chain:** no Node dependencies, CDN, hosted fonts, account system, analytics, or update checks.
- **Native desktop polish:** every character-profile tab scrolls, pages build on first use, list queries skip article bodies, streamed text or graph redraws are batched, and the editor toolbar reflows to the window width so the Tk app stays responsive.

## 30-second quick start

### Windows desktop app (no Python required)

Download and extract [`StoryLoom-1.0.0-windows-x64-portable.zip`](https://github.com/Lan-xi-2027/storyloom/releases/download/v1.0.0/StoryLoom-1.0.0-windows-x64-portable.zip), then run `StoryLoom.exe` inside the extracted `StoryLoom` folder. Keep that folder together. The article library opens directly; choose **Settings → Use offline demo** for a no-key tour, or pick a provider preset, fetch its models, and store your key once. Closing the native window stops background workers and exits.

This Windows 10/11 x64 portable application uses native Tk controls: no browser, WebView2, Node, HTTP server, or listening port. Configuration, articles, character profiles, and images live in `%LOCALAPPDATA%\StoryLoom`; the separate `demo-data` directory never overwrites the normal workspace. API keys entered in Settings are encrypted with Windows DPAPI for the current user in `%LOCALAPPDATA%\StoryLoom\credentials.json`, never in `config.toml` or backups. See [`docs/DESKTOP.md`](docs/DESKTOP.md) for usage, source builds, and packaging. Unsigned builds can trigger SmartScreen; only run software from a source you trust.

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
- **Other tools:** `web_search` fetches short public snippets only when the model decides it needs online facts.

Each turn streams text and tool events over SSE (`delta`, `tool_call`, `tool_result`, `error`, `cancelled`, `done`). Conversations are saved locally, so you can reopen earlier sessions and see every tool call and its result, including generated image thumbnails. Models must support function calling (OpenAI-compatible `tools`, or Anthropic Messages API tools). In offline demo mode, asking to illustrate an article runs a deterministic chain: list articles → read → choose a style → draft two prompts → render two local SVG images → summarize.

Agent API: `GET/POST /api/agent/sessions`, `GET/DELETE /api/agent/sessions/{id}`, and `POST /api/agent/sessions/{id}/messages` (server-sent events). Tool calls execute against the same local services as the rest of the app; nothing beyond your configured LLM, configured image backend, or an explicit `web_search` call sends data out.

## Data, privacy, and security

- All articles, prompt runs, jobs, settings, generated images, database migrations, and backups stay under `data_dir` (default `./data`).
- StoryLoom has no telemetry, usage statistics, account system, tracking pixels, or automatic update checks.
- **Only APIs you explicitly configure can receive the text you submit to them.** The demo uses no external API.
- The app binds to `127.0.0.1` by default. Binding to another address displays warnings; the app has no authentication and is intended for one trusted local user.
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
No. StoryLoom is a client for services you install and configure separately. No model weights are distributed.

**Why is there no default model name?**  
Model availability differs by provider and account. Presets provide only endpoint defaults; choose or type the model yourself.

**Where is my data?**  
Under the configured `data_dir`, normally `./data`. It is excluded from Git. Full backups are explicit user actions.

**Can I use it on a LAN?**  
It is designed for local single-user use and has no login. Changing the bind address is at your own risk; use a trusted network and appropriate firewall/reverse-proxy controls.

**Why English prompts with Chinese references?**  
Many image backends perform predictably with English tag-style prompts. The Chinese fields aid review but are never sent to the image backend.

## Roadmap

Future candidates (not promises): richer chapter organization, provider capabilities, accessibility checks, a desktop installer, and optional code signing. Docker remains optional.

## License

MIT — see [`LICENSE`](LICENSE). Copyright (c) 2026 **Lan-xi-2027**. Forks should replace the author and repository URLs with their own identity before publishing.
