# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [3.0.0] - 2027-01-03

LOFTER publishing, reliable autosave, a separate appearance field for character art, deep interface theming, and a phone companion served over the local network.

### Added

- **LOFTER integration (desktop).** A new **LOFTER** page signs in through your own local browser (Playwright-driven Edge/Chrome with a persistent profile), reads the LOFTER draft box, imports selected drafts into the article library (idempotent via `platform_links`, with batch selection and per-item progress), and publishes an article through the text composer in one of three modes: pre-fill only (recommended), save as draft, or auto-publish with result verification. Publishing limits and warnings are shown before you confirm; images are never uploaded to the LOFTER host and appear as `[图片]` placeholders. Diagnostics (`latest.json`, redacted) are written under the data directory. Long-form articles and long-series chapters are not automated yet.
- **Autosave for the native editor.** Edits are saved automatically after about 0.9 s of typing pause, at most 5 s of continuous typing, and when switching article, page, or closing the window. New untitled drafts are created on first save; failures are reported in the status bar without a modal, and the unsaved text stays in the editor.
- **Appearance field for character profiles.** A new **Appearance (face · hair · build)** field — face, hair, eye colour, skin, build, apparent age and demeanour, never clothing — is used by character extraction prompts, the prompt workshop, writing, and the creative agent. The **Outfit** field now holds only clothing and accessories, and both fields are independent tabs in the character workspace.
- **Theme engine and Appearance page (desktop, new in 3.0).** Deep interface customisation with 42 independent colour tokens (per-element colour pickers plus hex input, single-token restore and restore-all), six built-in presets (including a starry night theme), backgrounds (solid, gradient in two colours with angle, local image, and animated aurora / flow / stardust with speed and pause), frosted-glass panel strength, and live preview. Appearance is persisted in the data directory and restored on start. Tk has no per-widget alpha, so glass uses blended panel colours sampled from the background; the wallpaper shows through the shell margin and the preview.
- **Phone companion over the local network (desktop + phone web app).** A **Mobile sync** page in the sidebar starts and stops a LAN server (uvicorn in a background thread, default port 8787, automatic port fallback), shows the LAN addresses, the pairing token and a QR code (copyable when `qrcode`/Pillow are missing), and explains Wi-Fi, firewall, AP-isolation and security requirements. After pairing, a phone on the same Wi-Fi opens the responsive phone app in a browser: article library, rich-text reading and plain-text editing with autosave, streaming AI writing, AI assistant with tool calling, character profiles (appearance and outfit tabs, AI extraction, AI organise/merge, AI costume setting with up to six reference photos), relationship network, prompt workshop (prompt-only — no image generation), style templates, AI provider settings, and the LOFTER flow. The phone shares the same database and all changes appear on the desktop immediately.
- **Phone-specific API and security.** Every `/api/*` request requires a private/loopback client address (public addresses are refused with 403) and, except `GET /api/mobile/ping` and the static `/m/` app, a pairing token (`X-StoryLoom-Token` header or `?token=` query, constant-time compared; 401 JSON otherwise). The token lives in `data/mobile_sync.json` (never in portable backups), can be regenerated from the page (existing pairs drop immediately), and the server is off by default; if you leave it on, it starts again with the desktop. The phone app has no image-generation, image-library, setup, or backup endpoints; the creative agent on the phone hides and refuses the six image/local-image tools, and prompt-history `create_image` is forced to `false`.
- **Mobile-sync docs.** `docs/MOBILE.md` documents the architecture, API, routes, wiring, tests and limitations.
- **Bilingual interface.** All new labels, buttons, statuses and error hints (LOFTER, appearance, theme, mobile sync) are translated in English and Chinese.

### Changed

- Version 3.0.0. The desktop sidebar now has thirteen entries (LOFTER, Appearance, Mobile sync added); compact navigation thresholds keep them visible at 1080×700 and high DPI.
- `NativeRuntime` owns `lofter` and `mobile_sync`; closing the window closes the phone server and the LOFTER browser worker. Phone writes wake the desktop Tk thread through a coalesced refresh (articles, characters, relations, prompts, settings, LOFTER and assistant-tool changes).
- Windows portable builds now bundle FastAPI, uvicorn, Starlette, `qrcode` and the LOFTER browser driver plus `storyloom/mobile/static`; the legacy browser frontend (`web/`) is still excluded. The packaged app still opens no server unless you enable Mobile sync.
- `AgentService` accepts `disabled_tools` (default empty, so desktop and web behaviour is unchanged); the prompt workshop's `create_image` flag is ignored when the app has `allow_image_generation = False`.
- The portable README, desktop notes and readmes document the new features and their limits.

### Security

- The mobile server binds `0.0.0.0` only to serve the local network and is reachable only from private/loopback addresses; there is no TLS, so use it only on a network you trust. The QR code and URLs include the pairing token; regenerate it to revoke paired phones.
- The phone can update the provider settings (base URL, model, API key) — the key is stored through the same DPAPI credential store and is never returned by the phone API; only a fixed masked hint and a "configured" flag are exposed. Phone-side LOFTER login opens the login page on the computer, not on the phone.
- Portable backups exclude `mobile_sync.json`, the LOFTER browser profile and credentials.
- LOFTER has no public API; login, draft reading and publishing depend on LOFTER's web UI and are heuristic. No password or verification bypass is stored; diagnostics are redacted.

## [2.0.0] - 2027-01-01

Local image deployment assistant: check this computer's hardware, recommend a local model, download it and connect ComfyUI from the desktop app or through the creative agent.

### Added

- **Local image page (desktop).** A new **Local image** sidebar page drives a fixed four-step flow: probe GPU / VRAM / RAM / CPU / disk space; recommend the best model this computer can run and explain why the others do not fit; download a model in the background; then connect and test ComfyUI. The page supports manual download pages/links, choosing a destination folder, live progress with speed and ETA, cancellation, a step-by-step self-check and a test-image preview.
- **Built-in model catalog.** `src/storyloom/resources/models.json` ships seven verified checkpoints (Stable Diffusion 1.5, SDXL Base 1.0, Animagine XL 4.0 Opt, Illustrious-XL v1.1, SD 3.5 Large FP8, FLUX.1 schnell FP8, FLUX.1 dev FP8) with exact Hugging Face URLs, mirrors, file sizes, SHA-256 digests, VRAM/RAM requirements, licenses and workflow presets. Recommendation logic covers comfortable, runnable, CPU-only, insufficient-VRAM/RAM and insufficient-disk cases.
- **Resumable model downloader.** Background downloads to `<models root>/checkpoints` with `.part` resuming (`Range`), automatic restart when a server ignores the range, size and SHA-256 verification, disk-space preflight, cancellation that keeps the partial file, path-traversal and URL whitelist checks, and fallback from Hugging Face to hf-mirror.com and local Windows proxy / PAC candidates.
- **ComfyUI discovery, probe and launch.** Finds portable and desktop ComfyUI installs (environment variables, user folders, drive letter candidates and Comfy Desktop installs), probes `/system_stats` and the checkpoint list, prefers the running install, and can start a discovered local install (`python_embeded`, venv Python or the run_nvidia_gpu.bat launcher) while waiting for its API.
- **One-click setup and debugging.** `LocalImageService` updates and saves `config.image` (provider `comfyui`, base URL, checkpoint, workflow), starts ComfyUI when needed, and reports per-step checks (config, service, workflow bindings, checkpoint) plus a test generation saved under `data/images/localgen-test-*.png`. Demo workspaces never write real configuration.
- **Creative-agent deployment tools.** `inspect_local_image_environment`, `download_local_image_model` (start / status / cancel), `setup_local_image_backend` and `test_local_image_generation` are available in the desktop and web agent, with system-prompt guidance, manual download links on failure, and automatic desktop refresh of the Local image and Settings pages.
- **New workflow presets.** `sd35_txt2img.json`, `flux_schnell_txt2img.json` and `flux_dev_txt2img.json` are bundled in both `presets/workflows` and the packaged resources.
- **Bilingual interface.** All new labels, buttons, statuses and error hints have English and Chinese text; the sidebar now holds ten entries with compact navigation adjustments so all of them fit on smaller windows and high DPI.

### Changed

- Version 2.0.0.
- The agent's changed-domain map now includes `localgen` for download and setup tools, refreshing the Local image page and Settings after a successful call.
- README, desktop notes and portable readme describe the local image deployment workflow, the model catalog and its security boundaries.

### Security

- Model downloads accept only catalog model ids and catalog URLs; callers can never pass a URL, an arbitrary checkpoint name or an escaping destination folder.
- ComfyUI is launched only from a discovered installation's known entry point; remote base URLs are never started as local processes.
- Proxy fallback candidates come only from Windows Internet settings (registry `ProxyServer` / `AutoConfigURL` origin), not from model or tool arguments.

## [1.0.0] - 2027-01-01

First stable release. The desktop app becomes a complete local writing workbench with a rich-text editor.

### Added

- **Rich-text article editor (desktop).** Colour text from a quick palette or a custom colour picker, mark text red in one click, highlight passages, apply bold/italic/underline, and clear formatting. Undo/redo and font-size zoom (Ctrl +/−/0, Ctrl + mouse wheel) are available from the toolbar, the footer and the keyboard.
- **Images in articles.** Insert a local picture (PNG, JPG, WEBP, GIF or BMP) or pick a generated image from the image library. Pictures are copied into the workspace, shown inline in the editor, stored as portable Markdown references inside the article and included in backups. A missing file stays as a readable placeholder instead of being lost.
- **Find and replace.** Search inside the open article with all matches highlighted, jump between matches, replace the current match or replace all occurrences.
- **Writing statistics and save state.** The editor shows word/character/image counts, the current font size and a saved/unsaved indicator; article metadata shows the format and last update time.
- **Unsaved-change protection.** Switching articles or chapters, creating or importing articles, adding a chapter, saving settings, switching the demo workspace, restoring a backup and closing the app all ask to save or discard pending edits first (including title-only edits).
- **Responsive editor toolbar.** The formatting toolbar reflows into rows that fit the window width, so it stays usable in narrow windows and at higher DPI.
- **Refreshed desktop interface.** New colour palette, grouped sidebar with a redrawn brand mark and version chip, redesigned page headings, cards, buttons, selection/status colours and a cleaner article library with an empty-state hint.

### Changed

- **Portable rich markup.** Formatting is stored in article content as an HTML-like inline superset of Markdown (`<b>`, `<i>`, `<u>`, `<span style="color:…">`, `<span style="background-color:…">`, `![alt](images/articles/…)`). Plain text is unchanged, and AI writing, prompt generation, the creative agent and character extraction automatically receive readable text without markup.
- Article images are stored under `data/images/articles/` and travel with full backup archives (nested image folders are accepted and restored).
- Version 1.0.0; package metadata marks the project as production/stable.

### Fixed

- Saving a chapter keeps the chapter context, so later saves no longer overwrite the article body with the chapter text.
- The creative agent no longer erases formatting or embedded images when replacing the full text of a formatted article or chapter; it reports the restriction and suggests appending or editing in the desktop editor.
- Background failures (prompt generation, writing, character/relationship extraction and organisation) now restore disabled buttons and busy states instead of leaving the page stuck.
- Cancelling a running image generation when closing the app or applying new settings finalises the image record as failed instead of leaving a permanent `running` row, and the image worker stops cleanly.
- Demo and normal workspaces keep separate data directories when switching between demo and real providers in Settings.
- Saving settings writes back to the explicit `--config` file instead of the default location.
- Restoring a backup reloads the open article (and clears a stale editor if the node vanished); conflicting image files are overwritten so restored database paths show restored pictures; backups with a newer schema are rejected before the current database is replaced.
- Undo/redo with an empty history no longer marks the article dirty; prompt scene count is validated to 1–12; an empty prompt run clears stale fields; a chapter/article deleted externally is reported instead of falsely confirming a save; style template export/save failures show an error; settings catch secret-storage errors; relation merges reload the open character profile.
- The writing page no longer opens an unsaved-changes prompt for the hidden article page when saving a generated article.

## [0.8.3] - 2027-01-01

### Added

- **New built-in style "Warm Lamplight Night" (暖光夜话).** A cozy lamplit anime interior at night: warm amber practical lighting and bloom against a cool blue winter window, richly detailed lived-in backgrounds, soft cel shading with painterly gradients, and a quiet visual-novel CG finish. Available in the prompt workshop and the creative agent (`warm-lamplight-night`).

## [0.8.2] - 2027-01-01

### Added

- **Professional-grade image prompts from article text.** The prompt workshop and the creative agent's `draft_image_prompts` tool now ask the model for a large, production-ready prompt bundle per scene instead of a few tags: `positive_en` of about 180-320 words covering composition and camera, every character (age, build, hair, eyes, face, expression, pose, accessories and exact outfit), setting, lighting, colour, mood and motion, style and finish; a thorough `negative_en` with 20+ items; a 70-120 word `style_en`; and complete Simplified Chinese translations. Short tag lists are rejected and retried once with explicit detail feedback.
- **Character profiles in prompt generation.** Characters whose name or a multi-character alias appears in the source text contribute their role, age, gender, appearance, outfit and summary, so generated prompts keep recognised characters consistent. CJK names are romanized in the English fields and keep their original script in the Chinese fields, `source_quote` and `notes`.
- **Long-prompt output budget and batching.** Scene generation requests an 8k output budget and splits requests larger than three scenes into batches, so long professional prompts are not truncated; the five built-in style templates were rewritten as full professional descriptors.

### Changed

- **The final assembled prompt** now puts the detailed scene prompt before the style descriptor, so image backends that weight early tokens keep the subject, action and composition first.
- **Length warning threshold.** The advisory `promptlab.max_tokens_warn` default is now 600 (previously 75), since professional prompts are intentionally long; prompts are still never truncated.

### Fixed

- **English prompts no longer contain Chinese names or text.** The validator rejects CJK characters in `positive_en`, `negative_en` and `style_en` and the automatic repair pass asks for romanized names instead.

## [0.8.1] - 2026-12-31

### Fixed

- **Applying an AI outfit setting now saves it to the character profile.** The **Apply and save** (填入并保存) button in the AI outfit dialog previously only copied the text into the form field and required a second click on the profile's Save button, so generated settings were easily lost; it now fills the outfit field and writes the profile to the database in one step (creating the character when the form is new), keeps the dialog open with the result intact if saving fails, and scrolls the character page to the outfit field so the saved text is visible. Results longer than the 8000-character field limit are rejected with a clear message instead of failing silently at save time.

## [0.8.0] - 2026-12-31

### Added

- **AI costume setting for characters.** The character profile has a new `outfit` (服装设定) field, and the desktop character page has an **AI outfit setting** dialog: choose up to six reference images (JPG, PNG, WebP, GIF or BMP), optionally let the AI research the web, and add a free-form requirement. The model analyses the reference images, plans up to three short web searches for known characters or franchises, reads the public search snippets, and writes a structured costume setting (overall style, head, top, bottom, footwear, accessories, colours and materials) together with a list of uncertainties. The result is previewed in the dialog, can be edited, and is then written into the profile's 服装设定 field; the search queries and snippets that were used can be opened from the dialog.
- **Outfit settings are part of every character context.** Article extraction now fills the `outfit` field too, the creative agent can read and update it through `get_character`, `create_character` and `update_character`, writing prompts include it as `Outfit:`, profile merges carry it over, and the web character form exposes it.
- **Anthropic image input** for the costume analysis: the Anthropic provider translates OpenAI-style `image_url` content parts into Anthropic image blocks.

### Fixed

- **Readable failures for the outfit pipeline.** Reference-image analysis, research planning and final synthesis now report timeouts, rejected keys, rate limits and HTTP errors in plain language; a model that rejects image input points at the vision setting, and a failed web search is skipped instead of aborting the generation.

## [0.7.2] - 2026-12-31

### Fixed

- **Prompt generation no longer breaks on Chinese quotation marks.** The JSON repair step used to rewrite curly quotes (“ ” ‘ ’) into straight ASCII quotes before parsing, so a valid model reply whose strings contained Chinese dialogue quotes (for example `蓝晞：“假投降。蓝晓。”`) was corrupted and rejected with `Expecting ',' delimiter`. The parser now reads the reply as written first and only falls back to the smart-quote swap for replies that use curly quotes as JSON delimiters; truncated-response salvage keeps curly quotes intact too.
- **The creative agent no longer repeats a stale "image backend disabled" error.** Its system prompt now carries the live image backend status (configured provider, or a local ComfyUI/A1111 probe when the provider is `none`), so an old `Image generation is disabled` failure in the conversation history is not repeated once a backend is available.
- **Accurate retry hint.** A reply that finished normally (`finish_reason=stop`) with invalid JSON is now reported as malformed JSON instead of "the provider stopped the response early".

## [0.7.1] - 2026-12-31

### Added

- **ComfyUI workflows, generalized.** Existing ComfyUI workflows work as-is: both the API-format JSON and the UI-format JSON (`nodes`/`links`) saved from the editor are accepted. Prompt, negative prompt, seed, size and sampler nodes are detected automatically from common nodes (including Flux-style workflows without a negative prompt), a placeholder checkpoint such as `YOUR_MODEL.safetensors` is matched to an installed local model, and `image.bindings` / `image.model` remain available as explicit overrides. The bundled `presets/workflows/sdxl_txt2img.json` stays a generic template.
- **More image backends.** A1111 / Forge / SD.Next gain a checkpoint override (`image.model`), and an OpenAI-compatible image API backend is available. The desktop **Image service** settings now include a workflow browser, a model/checkpoint field and a **Test image backend** button.
- **Automatic local image backend detection.** When `[image] provider = "none"` (the default), StoryLoom probes a running local ComfyUI (`127.0.0.1:8188`) and A1111 / Forge / SD.Next (`127.0.0.1:7860`) at desktop startup and before generating an image, adopts the first reachable service, and writes it back to `config.toml` so later launches show it in Settings. Turn this off with `auto_detect = false` or the new **Auto-detect a local image backend** checkbox.

### Fixed

- **Misleading image backend test.** The native **Test image backend** button used to report success when the backend was `none`; it now performs local detection and, when nothing is reachable, explains what was probed and how to fix it.
- **Clearer disabled-backend error.** Generating an image with no backend now lists the local addresses that were probed instead of only saying a backend must be selected.

### Changed

- The desktop Settings page reflects an auto-detected backend in its **Image backend** and **Image backend URL** fields.

## [0.7.0] - 2026-12-31

### Added

- **Character and relationship tools for the creative agent.** `get_character`, `create_character`, `update_character` (partial field updates; an empty string clears a field), `create_relationship`, `update_relationship`, `delete_relationship` (characters resolve by numeric id or a unique exact name/alias), `read_chapter`, and `append_to_article` (extend a body without resending it).
- **Assistant-driven UI sync.** Successful write tools report a `changed` domain (`articles`, `characters`, `relations`, `prompts`, `images`); the desktop app refreshes the affected pages automatically.
- **Streaming tool-calling replies.** OpenAI-compatible providers stream assistant text while producing tool calls; the desktop assistant coalesces deltas before rendering. The linked article is previewed in the system prompt (title, chapter titles, opening text) to avoid an extra read round-trip.

### Fixed

- **Character-profile form could not scroll.** Each profile tab now has its own scroll container with a visible scrollbar and mouse-wheel support. The scrollbar stays 12 px wide at 100% / 125% / 150% display scaling — the canvas no longer requests a scaling-dependent width that pushed the scrollbar out, and the ttk scrollbar no longer collapses to 4 px.
- **Desktop lag.** Article lists use one lightweight two-query tree instead of loading every article body (`1131 ms → 15.6 ms` for a 201-article benchmark; service layer `1636 ms → 24.7 ms`); character lists read only displayed fields; page background tasks poll only while work is pending; agent and writing streams batch tokens before updating text widgets; the relationship graph throttles redraws and caches its force layout.
- **Page switching:** pages are built on first use instead of all nine being constructed at startup.

### Changed

- **Native UI refresh:** deeper navy sidebar with grouped navigation, brighter violet accent, softer surfaces, 12 px arrow-free scrollbars, a compact model chip in the status bar, and debounced live character search.
- **Agent limits and context:** up to 12 tool steps per turn (was 8); `list_articles` returns compact rows.

## [0.6.1] - 2026-12-31

### Fixed

- **Structured JSON replies from reasoning models.** Character extraction, relationship mapping, AI character merging, and prompt generation now disable DeepSeek reasoning (`thinking: {"type": "disabled"}`) and request JSON output for structured calls, so hidden reasoning tokens can no longer consume the whole output budget and leave an empty reply. Calls retry once after an empty, unparseable, or wrongly shaped reply (with a larger output budget), and a final failure now explains the cause in English and Chinese instead of showing `No JSON object found in the model response.`
- **Empty or missing completion content** is no longer converted to the literal text `None`; the provider finish reason is carried into diagnostics.
- **Minimum-height sidebar**: the footer badge and version label stay fully visible at 1080×700.

### Changed

- **Refreshed native desktop UI**: deeper indigo palette, soft card elevation, accent page headers and section titles, slimmer scrollbars, restyled buttons, inputs, tabs and checkboxes, a round brand mark, and a status bar showing the active model and status dot.
- **Lists and editors**: article and character lists show live counts, image rows show their IDs, prompt tabs are localized, and prompt history has its own scrollbar.
- **Relationship graph**: node monograms and soft shadows, directional arrowheads, a dotted background grid, selected-edge highlighting, and a relationship counter.

## [0.6.0] - 2026-12-31

### Added

- **Creative agent.** A new "Creative agent" page in the desktop and web app is a persistent, tool-calling assistant focused on writing and illustration. It can list/search/read articles, create or update articles, add or update chapters, list character profiles and relationships, read style templates, turn passages into prompt-workshop items, render them through the configured image backend, list recent images, and optionally run a public web search. Each step streams to the UI as text, tool-call cards, results, and image thumbnails.
- **Provider tool calling.** OpenAI-compatible providers send `tools` and parse `tool_calls`; Anthropic providers translate the history into `tool_use`/`tool_result` blocks and parse tool-use responses. The offline demo provider runs a deterministic article → prompt → image chain without network access.
- **Agent conversations.** The new `agent_sessions` and `agent_messages` tables keep conversations and every assistant/tool step, including tool arguments, parsed results and success state. Sessions can be created, opened and deleted; the first message auto-fills an empty title, and an article can be attached as current context.
- **Agent API:** `GET/POST /api/agent/sessions`, `GET/DELETE /api/agent/sessions/{id}`, and `POST /api/agent/sessions/{id}/messages` (SSE events: `delta`, `tool_call`, `tool_result`, `error`, `cancelled`, `done`).
- **Demo chain:** in offline demo mode, asking to illustrate an article lists articles, reads one, lists styles, drafts two prompt scenes, renders two local SVG images, and summarizes the result.

### Changed

- Database schema version 5 adds the `agent_sessions` and `agent_messages` tables (automatic migration with a pre-migration backup).
- Both navigations gain a Creative agent entry between AI writing and Character profiles; the desktop window binds it to Ctrl+7.

### Notes

- The agent requires a model with function-calling support. Models without tool support can still be used for the existing writing and prompt-workshop pages.
- Rendering images requires a configured ComfyUI/A1111 backend (or demo mode); without one the agent still produces prompt items and explains that rendering is disabled.

## [0.5.0] - 2026-12-31

### Added

- **Relationship network.** A new "Relationship network" page in the desktop app and web app renders the cast as an interactive graph of labeled relationships. Add, edit or delete relationships by hand, and let AI map relationships from the stored character profiles; AI-generated edges are refreshed on each run while manual edges are kept. API: `GET /api/characters/network`, `GET/POST /api/characters/relations`, `PATCH/DELETE /api/characters/relations/{id}`, `POST /api/characters/relations/extract`.
- **AI organize characters.** A new "AI merge characters" action reviews the whole roster and proposes merge groups for duplicate profiles (for example 阿绫 into 乐正绫 and 天依 into 洛天依), with a reason for each group. The proposal is shown for confirmation before anything is applied (`POST /api/characters/organize`, then `POST /api/characters/merge`).
- **Safe alias merging.** Prompts explicitly forbid merging different people whose names look similar: 乐正绫 (nickname 阿绫) and 洛天依 (nickname 天依) stay two people, and names that differ by one character (蓝晞, 蓝晓, 蓝汐) stay separate unless the profiles say otherwise. Merging folds alias lists, fills blank fields from duplicates, and remaps relationship edges.
- **Optional nickname lookup.** While organizing characters, the model may request a few web searches for simple nickname/alias facts (360 search with a Bing fallback); only character names are searched, snippets are treated as untrusted evidence, and the lookup can be turned off with one checkbox.
- **Alias-aware extraction merge.** Extracted profiles now merge by name, alias or nickname (for example 阿绫 into 乐正绫), prefer the fuller formal name, and never merge profiles just because they share a generic alias such as 姐 or 妹妹.

### Changed

- Database schema version 4 adds the `character_relations` table.
- Demo mode returns deterministic relationship data so the network and organize flows can be tried offline.

## [0.4.4] - 2026-12-31

### Added

- Character profiles now record basic details and speech details: `age`, `gender`, and `catchphrases`. The desktop and web character editors show and save the new fields, and extracted profiles fill them in from the article.
- The extraction prompt now asks for detailed dossiers (personality, appearance, background, relationships, speech style, catchphrases) backed by concrete facts from the text, written in the story's language.

### Changed

- Batch character-profile generation extracts up to four articles concurrently and reports progress as each article finishes, so a large batch reads much faster.
- Character extraction requests a larger completion budget (8192 tokens) and a longer timeout, avoiding truncated JSON on detailed multi-character articles.
- The character database schema migrates to version 3, adding the `age`, `gender`, and `catchphrases` columns.

### Fixed

- Character extraction no longer limits every field to two sentences. Fields that the text implies (for example age) can be filled with a clearly marked inference instead of being left blank.

## [0.4.3] - 2026-12-31

### Fixed

- Desktop batch character-profile picker: at 125%–150% display scaling the fixed-height dialog squeezed its button row (Select all, Clear, Generate profiles, Cancel) to zero height so the buttons disappeared. The dialog now sizes to its content, keeps the action row at the bottom, and is resizable.

### Changed

- The desktop article picker supports click-and-drag range selection (box-select across rows, auto-scrolling past the edges) and Ctrl+A to select all, and shows a live selected count.

## [0.4.2] - 2026-12-31

### Added

- Batch character-profile generation in the desktop and web character pages: pick any number of saved articles, or select all, and extract profiles from each one in a single run. Results merge into existing profiles by name; a failed article is reported without aborting the rest.
- `POST /api/characters/extract-batch` accepts `article_ids` (omit it for every article) and returns merged profiles with per-article outcomes.

### Fixed

- Character extraction from long articles no longer fails with "The JSON object is incomplete." when the model response is cut off; complete character entries are salvaged from truncated JSON instead of discarding the whole response.
- The extraction prompt now asks for the main characters with concise fields, lowering the chance of reaching the output limit on long articles.

## [0.4.1] - 2026-12-31

### Fixed

- Desktop article library: the batch-import button is now always visible. New article, single import, and batch import are full-width rows above the article list, so they are no longer squeezed out of the narrow sidebar at the minimum window size or at high DPI scaling.
- Desktop article editor: "Send to AI writing" and "Send to prompt workshop" now sit on their own row, keeping every editor action reachable in narrower windows.
- Desktop AI writing and prompt workshop: primary controls (replace/append output, insert @mention, prompt options, and generate prompts) reflow instead of clipping when text is enlarged by 125%–150% display scaling.
- Desktop window start-up size is clamped to the available screen so the lower controls stay reachable on smaller displays.

## [0.4.0] - 2026-12-31

### Added

- Batch article import in both the desktop article library and the web interface: select up to 50 `.md`, `.txt`, `.docx`, or `.docm` files at once and see a per-file success/failure summary.
- `POST /api/articles/import-batch` returns imported articles and per-file errors.

### Changed

- DOCX/DOCM text extraction now uses only the Python standard library (ZIP + WordprocessingML), including paragraphs, line breaks, and tables; it no longer requires the optional `python-docx` package. The `storyloom[docx]` extra was removed.
- Non-ASCII upload filenames are preserved for import titles and extension checks instead of being sanitized down to the suffix.

### Fixed

- Importing a `.docx` file from the portable Windows build failed with a missing `python-docx` dependency; Word documents now import normally.
- Web import rejected Chinese-named `.docx`/`.md`/`.txt` files because the sanitized filename lost its extension.
- Legacy `.doc` files now report a clear message asking for conversion to `.docx`.

## [0.3.0] - 2026-12-31

### Added

- Character-profile workspace: extract named characters from saved articles with the configured LLM, edit dossiers (appearance, personality, background, relationships, voice, notes), and reference selected profiles or `@name` mentions while writing.
- SQLite schema migration 2 with a `characters` table; existing v1 backups upgrade automatically on restore.
- Quick model-provider setup in the desktop Settings page: local (Ollama, LM Studio, llama.cpp) and commercial (OpenAI, DeepSeek, Moonshot, OpenRouter, SiliconFlow, DashScope, Zhipu, Anthropic) presets, one-click model-list fetching, and provider-aware chat/model paths.
- API keys entered in desktop Settings are encrypted with Windows DPAPI in `%LOCALAPPDATA%\StoryLoom\credentials.json`; environment variables still take precedence and keys never enter `config.toml` or backups.
- New provider presets (`siliconflow`, `dashscope`, `zhipu`, `anthropic`) and OpenAI-compatible model-endpoint derivation from the chat path.
- Character extraction in the offline demo provider, plus tests for characters, provider catalog, secret storage, and native UI workflows.

### Changed

- Redesigned native Tk interface: new color palette and typography, icon sidebar navigation, card-based pages, DPI-aware rendering, a scrollable Settings page, and keyboard shortcuts (Ctrl+S save; Ctrl+1…5 pages).
- Writing workspace restructured with a side panel for instructions, character profiles, and output actions.
- Prompt workshop keeps the editable prompt tabs visible at smaller window sizes and moves the final assembled prompt into its own tab.
- Documentation and security notes updated for character profiles, provider presets, and desktop key storage.

## [0.2.0] - 2026-12-31

### Added

- Native Windows desktop application with a portable `StoryLoom.exe` distribution, original icon, version metadata, and third-party license notices.
- Isolated desktop data and demo workspaces under the Windows per-user application-data directory.
- Pure native Tk window with no browser, WebView, HTTP server, or listening port; background workers stop on exit.
- Native article/chapter editing, streaming writing and cancellation, prompt editing/export, style management, image preview/retry, provider settings, and backup/restore.
- Isolated offline demo choice for desktop users and an optional `storyloom-desktop` source entry point.
- Reproducible Windows packaging and packaged executable smoke-test scripts, desktop documentation, and lifecycle regression tests.

### Changed

- Setup writes configuration through a validated temporary file before atomically replacing the destination.
- API and frontend version metadata use the shared package version.

## [0.1.0] - 2026-12-31

### Added

- Local article library with search, Markdown/TXT import, optional DOCX import, chapters, and safe reading previews.
- OpenAI-compatible and Anthropic LLM providers with streaming continuation/rewriting, cancellation, JSON generation, connectivity checks, and readable sanitized errors.
- Prompt workshop with generic style presets, custom YAML/JSON styles, multi-scene generation, one repair retry, editable English/Chinese prompt fields, deduplication, weighted-tag preservation, length warnings, and JSON/CSV/TXT export.
- ComfyUI and A1111-compatible image backends, queued generation, retries, local image gallery, and reproducibility metadata.
- SQLite schema migrations with automatic backups and portable, staged ZIP backup/restore with path-traversal and archive-bomb defenses.
- Bilingual responsive native web interface, first-run wizard, settings, demo mode, CLI doctor, and start scripts.
- Offline demo with fictional content and fake local providers; no API key or external request required.
- Cross-platform CI, provider/configuration/security tests, 70% coverage gate, contribution/security/conduct documentation, and MIT licensing.

### Security

- Loopback-only default binding and visible non-loopback warnings.
- API keys are environment-only and excluded from settings, logs, examples, and backup configuration.
- Escaped Markdown raw HTML, safe image paths, restricted archive members, and upload/expansion limits.
- No telemetry, account system, hosted front-end resources, or automatic update requests.

[Unreleased]: https://github.com/Lan-xi-2027/storyloom/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/Lan-xi-2027/storyloom/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/Lan-xi-2027/storyloom/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Lan-xi-2027/storyloom/releases/tag/v0.1.0
