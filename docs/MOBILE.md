# StoryLoom v3.0 · 手机版（局域网同步）

手机用浏览器访问电脑端内置的局域网服务，直接读写**同一份 SQLite 数据与同一份 AI 配置**，因此不存在单独的同步协议：电脑上改了，手机刷新就能看到；手机上改了，电脑端页面会收到刷新通知。手机端**不提供任何生图能力**，其余功能保留。

- 入口：电脑端「手机同步」页 → 「开启手机同步」→ 手机扫码或打开 `http://<电脑局域网 IP>:8787/m/?token=<令牌>`。
- 仅当用户在桌面端点击开启后才会监听；默认不监听任何端口。
- 不做 APK；手机浏览器访问即可，支持 iOS/Android 主屏幕书签（`apple-mobile-web-app-capable` / `theme-color`）。

## 1. 架构

```
Desktop NativeRuntime
├─ config / database / lofter / secrets …（原有）
├─ mobile_sync = MobileSyncService(runtime, notify)
│    ├─ 状态文件 <data_dir>/mobile_sync.json  {version, port, token, bind, enabled}
│    ├─ start(): uvicorn.Server + Config 守护线程，绑定 0.0.0.0:<port>
│    └─ create_mobile_app(runtime, service=self, notify=…)
│         ├─ 复用路由：/api/settings /api/articles /api/agent /api/writing /api/characters /api/promptlab
│         ├─ 手机专用路由：/api/mobile/*（本包 routes.py）
│         ├─ 中间件：私网校验 → 令牌校验 → 记录客户端 → 写操作成功后 notify(domain)
│         └─ 静态：/m/ → storyloom/mobile/static/（index.html + 原生 ES 模块，无构建链、无 CDN）
```

### 关键设计

- **鉴权**：所有 `/api/*` 先校验 `request.client.host` 属于私网/回环地址（`10/8`、`172.16/12`、`192.168/16`、`127/8`、`169.254/16`、`::1`、`fc00::/7`、`fe80::/10`，含 IPv4-mapped IPv6），否则 403。除 `GET /api/mobile/ping` 外，其余 API 需要令牌：请求头 `X-StoryLoom-Token: <token>` 或查询参数 `?token=<token>`，`hmac.compare_digest` 常量时间比较，缺失/错误 → 401 JSON。`/m/*` 静态文件与 `/api/mobile/ping` 不需要令牌。
- **令牌**：`secrets.token_urlsafe(24)`，保存在 `<data_dir>/mobile_sync.json`（POSIX `0600`），**不写进 config.toml / 便携备份**；`regenerate_token()` 轮换（运行中会重启服务，旧令牌立即失效）。
- **不暴露**：`docs/openapi/redoc` 全关；`routes.images`、`routes.backup`、`routes.setup` 不挂载；`/api/images*`、`/api/backup*`、`/api/setup/*` 在手机 app 上均为 404。
- **生图禁用**：
  - `app.state.allow_image_generation = False`：`POST /api/promptlab/generate` 即使收到 `create_image: true` 也会强制 `False`（`routes/promptlab.py` 最小改动）。
  - `app.state.disabled_tools = MOBILE_DISABLED_TOOLS`：`routes/agent.py` 的 `service()` 把该集合传给 `AgentService(disabled_tools=...)`。
  - `AgentService`：发给模型的工具 schema 过滤掉禁用工具；模型若仍强行调用则返回 `{"error": "This tool is disabled on this client."}` 且不执行（事件 `tool_result` 的 `ok=false`）；`_system_prompt` 末尾追加 "Client restrictions" 说明。禁用集合：`generate_images`、`list_images`、`inspect_local_image_environment`、`download_local_image_model`、`setup_local_image_backend`、`test_local_image_generation`。`draft_image_prompts` **保留**（只写提示词，`persist(..., create_image=False)` 硬编码）。
- **整文件**：无任何 `http(s)://` 外链、无 CDN、无在线字体；所有动态文本用 `textContent`/DOM API 写入；文章富文本由 `renderRich()` 白名单解析（只认 `<b>/<i>/<u>`、`<span style="color|background-color:#rrggbb">`、`![alt](images/articles/x.png)`，其余 `<...>` 按普通文字显示），图片走受令牌保护的 `/api/mobile/media?path=images/articles/...`（仅允许 `images/articles/` 下的图片后缀，防目录穿越）。
- **桌面刷新通知**：手机 app 的 HTTP 中间件在写请求（POST/PUT/PATCH/DELETE）返回 < 400 后，根据 method+path 映射域并调用 `notify(domain)` → `MobileSyncService.notify_change(domain)` → 构造时传入的 `notify` 回调。映射：
  | 路径前缀 | domain |
  | --- | --- |
  | `/api/articles*` | `articles` |
  | `/api/characters*`（含 `/relations*`） | `characters` / `relations` |
  | `/api/promptlab*` | `prompts` |
  | `/api/agent*`（发送消息） | `agent` |
  | `/api/mobile/llm`（不含 `/test`、`/models`） | `settings` |
  | `/api/mobile/lofter*` | `lofter`（草稿导入成功还会额外通知 `articles`） |
  | `/api/mobile/outfit` | 无（不写库） |
  `notify` 回调异常被吞掉，不影响手机请求；`notify_change` 还记录 `last_change = {domain, at}` 供状态显示。**建议**：`NativeRuntime.__init__` 里把 `notify` 接到桌面线程安全刷新（例如 `ledger` 式的一次性 `app.after` 合并刷新，见 §6）。
- **客户端统计**：中间件记录已鉴权请求的客户端 IP 与 `last_seen`（只保存在内存）；`status()` 返回 `clients`（去重 IP 数）与 `last_seen`。
- **LAN 地址**：`lan_ips()` 用 `socket.gethostbyname_ex(hostname)` + UDP `connect` 探测路由表（不发包），过滤出 192.168/10/172/169.254 并按优先级排序；没有可用地址时 `status()` 的 `hint` 给出提示。URL 形如 `http://<ip>:<port>/m/?token=<token>`。
- **端口**：默认 8787；启动前探测空闲端口，被占用自动尝试后续最多 19 个（`MOBILE_MAX_PORT_ATTEMPTS=20`），全部占用则报 `端口 8787-8806 都被占用…` 的清晰错误；实际端口写回状态文件。
- **状态持久化**：`<data_dir>/mobile_sync.json`，字段 `version=1/port/token/bind/enabled`；缺失时惰性创建；损坏时在内存中轮换新令牌；写入用临时文件 + `os.replace`。`enabled` 记录用户上次是否开启：**构造时 `autostart=True`（默认）会因 `enabled=true` 自动启动**，`autostart=False` 不启动；`start()` 成功写 `enabled=true`，`stop()`/启动失败写 `enabled=false`。

## 2. 文件清单

| 文件 | 说明 |
| --- | --- |
| `src/storyloom/mobile/__init__.py` | 导出 `MOBILE_DISABLED_TOOLS`、`MobileSyncService`、`create_mobile_app`（惰性导入，避免轻量常量导入时拉起 uvicorn/FastAPI） |
| `src/storyloom/mobile/constants.py` | 禁用工具集、默认端口/绑定、状态文件名、请求体上限等常量 |
| `src/storyloom/mobile/auth.py` | `is_private_client`、`is_loopback_client`、`token_matches`、`request_token`、`domain_for_path`、`ANONYMOUS_API_PATHS` |
| `src/storyloom/mobile/service.py` | `MobileSyncService`：状态文件、令牌、`lan_ips()`、`start/stop/close/status/regenerate_token/record_client/notify_change` |
| `src/storyloom/mobile/app.py` | `create_mobile_app(runtime, *, service=None)`：中间件、异常处理器、复用路由、静态挂载、重定向 |
| `src/storyloom/mobile/routes.py` | `/api/mobile/*` 路由：ping/info/library/media/outfit/llm*/lofter* |
| `src/storyloom/mobile/static/index.html` | 外壳（顶栏、5 个底部 Tab、toast、modal 容器） |
| `src/storyloom/mobile/static/styles.css` | 移动优先样式（360–430px 宽、安全区、深色模式变量） |
| `src/storyloom/mobile/static/core.js` | DOM 工具、API/SSE 封装、路由（history/pushState）、弹层、富文本渲染、自动保存、图片压缩 |
| `src/storyloom/mobile/static/views-main.js` | 文章库、文章/章节编辑（自动保存）、AI 写作（SSE）、AI 助手（SSE+工具折叠）、角色档案（AI 提取/整理合并/服装设定） |
| `src/storyloom/mobile/static/views-more.js` | 更多、提示词工坊（不出图）、风格模板、关系网、AI 接入设置、老福特、配对与连接、配对页 |
| `src/storyloom/mobile/static/app.js` | 入口：读取 `?token=` 或 localStorage、绑定外壳事件、首屏渲染 |
| `src/storyloom/native/mobile.py` | `MobileSyncPage(Page)`：桌面「手机同步」页（状态、开关、地址复制、令牌显示/隐藏/复制/重新生成、二维码、帮助文案） |
| `src/storyloom/services/agent.py`（最小改动） | `AgentService.__init__(..., disabled_tools=())`、`_tool_schemas()`、`_system_prompt` 追加说明、`stream_reply` 拒绝被禁工具、`DISABLED_TOOL_RESULT`、`_disabled_tools_note` |
| `src/storyloom/routes/agent.py`（最小改动） | `service()` 传 `disabled_tools=getattr(request.app.state, "disabled_tools", ()) or ()` |
| `src/storyloom/routes/promptlab.py`（最小改动） | `generate()` 中 `payload.create_image and allow_image_generation`（`app.state.allow_image_generation` 默认 True，不影响原行为） |
| `tests/test_mobile.py` | 23 项：鉴权/私网、复用路由与 notify、agent 禁用工具（含 demo 端到端）、outfit 校验与清理、LLM 保存/掩码/校验、老福特假服务转发与错误映射、服务生命周期/令牌/端口、静态资源断言 |
| `tests/test_mobile_native.py` | 3 项：离屏 Tk（`root.withdraw()`）构建页面、点击开启/停止真实 127.0.0.1 临时端口服务、无服务时降级 |
| `docs/MOBILE.md`、`docs/i18n-mobile-keys.md` | 本文档与 i18n 键清单 |

## 3. 公开 API

### `MobileSyncService(runtime, notify=None, *, autostart=True)`

`runtime` 为 `NativeRuntime`（需要 `.config`、`.database`、`.data_dir`）。`notify(domain: str)` 为桌面刷新回调（可选，任何异常都会被吞掉）。

| 方法/属性 | 说明 |
| --- | --- |
| `status() -> dict` | `{running, host, bind, port, urls, token, lan_ips, local_url, clients, last_seen, last_change, error, hint, demo, version, enabled}`。`host` 为首个 LAN IP（无则 `127.0.0.1`）；`urls` 仅在运行时为 LAN 访问地址；`local_url` 仅运行时为本机地址；`error` 为上次启动/状态错误 |
| `start() -> dict` | 幂等；启动 uvicorn 守护线程并等待就绪（最长 12 秒）；成功写 `enabled=true` 并返回新的 `status()`；失败清理线程、写 `enabled=false`、抛 `RuntimeError(清晰中文原因)` |
| `stop() -> bool` | 优雅停止（`should_exit=True` + `join`，失败再 `force_exit`）；原来在运行且已停止返回 `True`，否则 `False`；写 `enabled=false` |
| `close()` | 等同上，吞掉异常 |
| `regenerate_token() -> dict` | 生成新令牌并写盘；若正在运行则重启服务；返回新 `status()` |
| `token` / `port` / `running` / `state_path` | 只读属性 |
| `record_client(host)`、`notify_change(domain)` | 中间件/路由内部使用，线程安全 |

> 线程安全：生命周期与状态读写用 `RLock`；客户端统计与 `last_change` 用独立小锁；`notify` 回调在锁外调用。

### `create_mobile_app(runtime, *, service=None) -> FastAPI`

- 独立使用（测试/嵌入）：`create_mobile_app(runtime)` 会自动解析令牌：`service.token` → `runtime.mobile_sync.token` → 读取/创建 `<data_dir>/mobile_sync.json`。
- `app.state`：`config`、`database`、`runtime`、`mobile=True`、`desktop=False`、`disabled_tools=MOBILE_DISABLED_TOOLS`、`allow_image_generation=False`、`notify`、`service`、`token`、`lofter_login`。

## 4. 路由清单

### 复用的既有路由（挂在手机 app）

`GET /api/settings`（`public_dict()`，无 API Key 明文；已确认 `llm.api_key_configured` 仅为布尔）、`/api/articles/*`、`/api/characters/*`（含 `extract`、`extract-batch`、`organize`、`merge`、`network`、`relations*`、`relations/extract`）、`/api/promptlab/*`（styles CRUD/import/export、generate、runs、items、export）、`POST /api/writing/generate`（SSE）、`/api/agent/*`（sessions、messages SSE；`disabled_tools` 已传入）。

### 手机专用路由（`/api/mobile`）

| 方法 路径 | 说明 |
| --- | --- |
| `GET /ping` | 匿名（仅本机/私网）；`{ok, name:"StoryLoom Mobile", version}` |
| `GET /info` | 版本、`demo`、`provider/model/preset`、`llm`（不含 Key）、`features: {images:false, localgen:false, mobile:true, outfit:true, promptlab:true, lofter:bool}` |
| `GET /library?q=` | 文章列表 + `chapters` 行（章节数）；等价于 `ArticleService.list_tree`（既有 `/api/articles` 不含章节数） |
| `GET /media?path=images/articles/x.png` | 文章内联图片（受令牌保护）；只允许 `images/articles/` + 图片后缀，经 `article_image_path` 安全解析 |
| `POST /outfit` | AI 服装设定。JSON：`{character_id? | character:{...}, images?: [{name, data_base64}], use_web?: bool, hint?: str}`。最多 6 张；每张 ≤ 20 MB；MIME 白名单 JPG/PNG/WebP/GIF/BMP（按扩展名或魔数识别，data URL 前缀会被剥离）；base64 校验；写入 `<data_dir>/mobile_tmp/outfit/<uuid>/ref-N.ext` 后调用 `runtime.generate_outfit(character, paths, use_web=…, hint=…)`，`finally` 删除临时目录及空父目录。返回 `{outfit, uncertainties, queries, lookups, observed, image_notes, images}`（`services/outfit.py` 原样）。错误：404 角色不存在、422 缺角色/base64 非法/超过 6 张/模型阶段失败、413 单张超限、415 类型不支持、503 运行环境无 `generate_outfit`。请求体 > 160 MB 直接 413 |
| `GET /llm` | `{llm: {provider, preset, base_url, chat_path, model, api_key_env, api_key_configured, api_key_hint:"••••••••" 或 "", resolved_base_url, resolved_chat_path, demo}, presets: [catalog 条目], providers: [...]}`。**永不回传明文 Key** |
| `POST /llm` | 保存 LLM 设置。Body：`{provider, preset, base_url, chat_path?, model, api_key?}`。校验（含 demo 模式下对真实 provider 也要求 model/base_url）→ 就地更新 `runtime.config.llm` → `api_key` 非空时 `runtime.store_api_key(key)`（SecretStore + 环境变量；无该方法时退回环境变量）→ `save_desktop_config(runtime.config, runtime.config.source_path)` 写 `config.toml`（Key 不写入 TOML）→ 返回 `{ok, saved_key, restart_required:false, llm: 掩码信息}`。保存后即时生效，无需重启；桌面端收到 `settings` 域通知 |
| `POST /llm/test` | 用候选配置（可带未保存的 `api_key`，探测期间临时写入环境变量并在 `finally` 恢复）调用 `create_llm(...).health()`；成功 200 `{ok, provider, model, health}`；失败 502 `{detail: 中文原因}` |
| `POST /llm/models` | 同上临时 Key 逻辑，调用 `create_llm(...).list_models()`，返回 `{models:[...]}`（排序去重）；失败 502 |
| `GET /lofter/status` | 始终 200：`runtime.lofter` 为 None 时 `{available:false, logged_in:false, message, reason, login}`；否则 `service.status()` 归一化 + `account_name` + `login`（见下） |
| `POST /lofter/login` | 适配 `LofterService.open_login()`（阻塞等待登录，最长 5 分钟）。校验可用性后启动守护线程调用，**立即返回** `{ok, opened:true, pending:true, running:true, message:"已请求在电脑上打开老福特登录页…"}`；`app.state.lofter_login = {running, ok, error, logged_in, started_at}` 记录后台结果，手机轮询 `GET /lofter/status` 的 `login` 字段；登录成功由 `LofterService` 写 `session.json`，`status.logged_in` 变为 true |
| `POST /lofter/logout` | `service.logout()` → 归一化状态 + `ok:true`；错误映射见下 |
| `GET /lofter/drafts` | `service.list_drafts()` → `{items:[{id,title,updated_at,kind,url,word_count}], total}`，按 `updated_at` 倒序 |
| `POST /lofter/drafts/import` | Body `{drafts?: [draft 对象...], ids?: [str...]}`（优先 `drafts`；`ids` 依赖服务端 `_last_drafts` 缓存）。同步调用 `service.import_drafts(selected, ArticleService(db))` → `{items:[{remote_id,title,status,article_id,error}], total, imported, updated, skipped, failed}`；有新增/更新时额外 `notify("articles")` |
| `POST /lofter/publish` | Body `{article_id, title?, tags?: str|list, mode?: "assist"(默认)|"auto"|"draft", kind?: "text", chapter_id?, allow_image_placeholders?: false}`。调用 `service.publish_article(article_id, options)` → 原样返回 `{ok, mode, status(filled/published/draft_saved/failed), filled, verified, title, tags, tags_filled, warnings, error, message, url, article_id, chapter_id}` |
| 老福特错误映射 | `LofterError / LofterUnavailableError / LofterNotLoggedInError / LofterLoginTimeout` → 503 + 原文案；`ValueError`（如非法选项、标题非文本）→ 422；其他 → 502 `老福特操作失败：…`；`runtime.lofter` 为 None 或 `closed` → 503 清晰原因 |

> 老福特端点为同步 `def`（FastAPI 放线程池），不会阻塞事件循环；手机端 fetch 不设短超时，页面显示"可能需要 1–3 分钟"的 loading。登录为即时返回 + 轮询。**适配层按 `storyloom/lofter/service.py` 的实际签名实现**（`open_login(timeout=300.0)`、`status()`、`logout()`、`list_drafts() -> list`、`import_drafts(selected, article_service, progress=None) -> list`、`publish_article(article_id, options) -> dict`），不使用鸭子类型猜测。

## 5. 手机端 Web 应用（`static/`）

纯静态原生 ES 模块（`app.js` 入口 → `core.js` + `views-main.js` + `views-more.js`），无构建步骤、无外部资源。

- **配对**：启动读 URL `?token=`（读到后立即从地址栏移除并写入 `localStorage["storyloom.mobile.token"]`）或 localStorage；请求头统一带 `X-StoryLoom-Token`；401 时回到配对页并提示"配对令牌已失效…"；配对页输入令牌后先 `GET /api/mobile/info` 验证再进入。顶栏显示连接状态（20 秒 `/api/mobile/ping` 轮询 + 请求成功/失败即时更新）、返回、刷新。
- **底部导航**：文章｜写作｜助手｜角色｜更多。用 `history.pushState/popstate` 维护视图栈，返回键/浏览器后退可用。
- **文章库**（`/api/mobile/library`）：搜索（防抖 280ms）、列表（更新时间、章节数、格式标签）、新建（弹层输入标题 → `POST /api/articles`）、打开。
  - **编辑器自动保存**（`createAutosave`）：停笔 0.8 秒防抖保存，连续输入最长 5 秒必落盘；状态显示「已保存 ✓ / 有未保存的修改 / 保存中… / 保存失败（点此重试）」；切换文章、切换阅读/编辑、切换页面（`go` 前 flush）、`visibilitychange` 隐藏、`pagehide`、`beforeunload` 都会 flush（`PATCH /api/articles/{id}`，标题+正文；标题为空时拒绝并提示）。
  - **富文本**：检测到 StoryLoom 富文本标记时默认进入「阅读」视图（`renderRich()` 安全 DOM 渲染，图片走 `/api/mobile/media`）；进入「编辑」时显示原始标记（保存原样保留）并给出黄色提示；提供显式「转为纯文本编辑」（`richToPlain`）按钮，保存后才会真正去掉格式。纯文本/新文章默认直接编辑。
  - **章节**：列表、新建（`POST /api/articles/{id}/chapters`）、打开章节单独编辑（`PATCH /api/articles/chapters/{cid}`，同样自动保存/富文本提示）、删除（确认）。
  - 删除文章/章节需确认弹层。
- **AI 写作**：来源正文（手动或「从文章带入」`GET /api/articles/{id}`）、模式（续写/改写）、补充要求、角色多选（`/api/characters`）；`POST /api/writing/generate` `fetch + ReadableStream` 解析 SSE（`delta/done/error/cancelled`），可中途停止（AbortController）；显示所用 provider/model 与演示模式提示；结果可「保存为新文章」（`POST /api/articles` `format: "text"`）或「追加到带入的文章」（`GET` 后 `PATCH content = 原文 + 空行 + 结果`）。来源文本与流式输出不会因重绘丢失。
- **AI 助手**：会话列表（`/api/agent/sessions`）、新建（可关联文章）、删除、进入会话；`GET /api/agent/sessions/{id}` 历史消息（用户/助手/工具）；发送 `POST .../messages` SSE：`delta` 实时追加、`tool_call`/`tool_result` 以 `<details>` 折叠（参数/结果 JSON，最多显示 3200 字符，不展示图片）、`error`、`done`、`cancelled`；工具结果里的 `changed` 域记入 `dirtyDomains`；可随时切换"文章上下文"（随下一条消息的 `article_id` 生效）；停止按钮 abort；刷新后历史由服务端保留。手机端无任何生图入口。
- **角色档案**：搜索/列表/新建/编辑全部字段（`name, aliases, role, age, gender, summary, appearance, outfit, personality, background, relationships, voice, catchphrases, notes`）；**「长相 appearance」与「服装设定 outfit」分成两张卡片独立编辑**；显式「保存角色」（`POST`/`PATCH`），未保存徽标与离开提醒。
  - **AI 提取**：弹层勾选文章（全选/多选）→ 1 篇走 `POST /api/characters/extract {article_id}`，多篇走 `POST /api/characters/extract-batch {article_ids}`；等待时 loading；结果展示涉及角色与逐篇结果（`items/articles/articles_total/articles_failed`）。
  - **AI 整理**：`POST /api/characters/organize {use_web}` → 展示 `groups[{keep_id,keep_name,merge_ids,merge_names,reason}]`；每组「确认合并」二次确认 → `POST /api/characters/merge {keep_id, merge_ids}`。
  - **AI 服装设定**：参考图 ≤ 6 张（相册多选，`prepareImageFile` 用 canvas 压到长边 1600 的 JPEG，失败回退原图；缩略图可移除）、联网资料开关（演示模式自动离线并标注）、补充要求；`POST /api/mobile/outfit`（不设短超时，显示 1–3 分钟 loading）；结果可编辑，展示 `uncertainties`/`image_notes`/`observed`（折叠）；「填入并保存」直接 `PATCH /api/characters/{id} {outfit}`，「仅填入表单」则写入表单待统一保存。未保存的新角色不能生成。
- **关系网**：`GET /api/characters/relations` 列表（来源/目标/标签/说明/手动或 AI）；添加（源/目标下拉、标签、说明 → `POST`）、编辑（两步弹层改标签与说明 → `PATCH`）、删除（确认 → `DELETE`）；「AI 识别关系」`POST /api/characters/relations/extract`（同步等待，提示耗时）；展示 `added/skipped`。
- **提示词工坊**：来源文本（可带入文章）、风格下拉（`/api/promptlab/styles`）、场景数 1–12、尺寸（1024×1024 / 832×1216 / 1216×832）；`POST /api/promptlab/generate` **固定 `create_image: false`**（后端强制兜底），等待 loading；结果按场景展示可编辑字段（`positive_en/negative_en/style_en/positive_zh/negative_zh/style_zh/notes`），逐场景 `PATCH /api/promptlab/items/{id}` 保存；导出 `GET /api/promptlab/runs/{id}/export?format=json|csv|txt&english_only=…` → 复制（HTTP 非安全上下文下 `navigator.clipboard` 不可用时退回 `execCommand('copy')`，再不行弹出全文供长按复制）或下载 blob；历史 runs 列表（`GET /api/promptlab/runs`）点击载入。**页面上没有任何"生成图片"按钮或图片预览**。
- **风格模板**：列表（`/api/promptlab/styles`）、新建/编辑（`id,name,name_en,description,style,positive,negative,notes`；id 前端校验 `^[a-z0-9][a-z0-9-]{0,63}$`）、删除（确认；内置风格会被服务端 404 拒绝并 toast 原文）、导出 YAML/JSON（blob 下载）、导入（multipart `POST /api/promptlab/styles/import`，支持 .yaml/.yml/.json）。
- **AI 接入设置**：`GET /api/mobile/llm` → 当前 provider/preset/base_url/chat_path/model、`api_key_configured` 徽标、预设列表（catalog 12 项，含本地/自定义标记）、provider 类型；表单：服务商预设（切换自动带出 provider/base_url/chat_path/推荐模型 chips）、Provider、Base URL（省略协议自动补全：本地地址 http，其余 https）、Chat Path（高级）、模型（输入 + 拉取后的模型 chips）、API Key（password，留空表示不改）；「测试连接」`POST /api/mobile/llm/test`、「拉取模型列表」`POST /api/mobile/llm/models`、「保存设置」`POST /api/mobile/llm`；失败在页内显示错误且**不清空输入**；保存成功后清空 Key 输入并刷新"已保存"徽标。无任何生图设置。
- **老福特**（更多 → 老福特）：状态卡片（可用/不可用、已登录/未登录、账号昵称、电脑浏览器是否打开、message、登录进行中/失败原因）、「打开登录页（在电脑上）」→ `POST /lofter/login` 后每 2.5 秒轮询 `GET /lofter/status`（最长约 6 分钟）直至登录或失败、「刷新状态」、「退出登录」（确认）；草稿箱：「刷新草稿箱」`GET /lofter/drafts`，全选/多选，「导入选中（N）」`POST /lofter/drafts/import {drafts:[...]}`，结果展示 `新增/更新/跳过/失败` 汇总与逐条状态；发布：选文章（`/api/articles`）、章节（按文章加载）、标题（默认文章/章节标题，可改）、标签（逗号或空格分隔）、发布方式（默认「仅预填」，另有「存为草稿」「自动发布」——后者二次确认）、图片占位符开关；`POST /lofter/publish` → 结果横幅（`filled/published/draft_saved/failed`）、`warnings`、标签与标题。不可用时状态卡显示原因，其余按钮禁用/接口 503。
- **更多 / 配对与连接**：功能菜单、应用信息（当前模型、AI 接入、老福特可用性、演示模式徽标）；配对页显示令牌（默认掩码、显示/隐藏、复制、重新配对清空本地令牌回配对页）、连接信息、安全说明。
- **中文界面**；浅色底 + 主色 `#5a58d6` + 圆角卡片 + 安全区 `env(safe-area-inset-*)`；`prefers-color-scheme: dark` 自动深色；输入框 16px 防 iOS 聚焦放大；`viewport-fit=cover`；按钮 ≥ 44px。
- **XSS**：服务端文本一律 `textContent`；`h()` 只设属性/文本；富文本白名单解析（未知标签按文本显示）；未使用 `innerHTML` 注入任何服务端数据。

## 6. 接线要求（lead）

> **状态：已全部接线完成（2027-01-03）。** 实际落地：`native/runtime.py` 以 try/except 延迟导入并在 `__init__` 构造 `MobileSyncService(self)`（`autostart=True`，失败则为 `None`），`close()` 已收尾；`native/app.py` 加入 `MobileSyncPage`、`PAGE_CLASSES["mobile"]`、系统组 `("appearance", "settings", "mobile")`，并在 `__init__`/`apply_config` 里设置 `mobile.notify = self._on_mobile_change`（在 uvicorn 线程调用时经 `root.after(0, …)` 回主线程，按域合并 160 ms 后调 `_refresh_domain`，`"lofter"` 刷新 articles 与 lofter 页、`"agent"` 刷新 articles/characters/relations/prompts，关闭窗口/重建运行时前取消挂起的刷新）；`native/widgets.py` 的 `NAV_ITEMS` 末尾加 `("mobile", "▢", "nav.mobile")`；`native/i18n.py` 已加入 34 个键；`tests/test_native_localgen.py` 的 NAV 断言已同步为 13 项；`scripts/build_windows.py` 已加 `storyloom.mobile*` hidden imports、`qrcode.image.pil` 与 `mobile/static` 数据文件；`scripts/smoke_native_windows.py` 已改为校验打包内有 `storyloom/mobile/static/index.html`、无 `mobile_sync.json`，并以最小化不抢焦点方式启动窗口。打包与冒烟通过。以下各节保留原始接线说明作为参考。

### 6.1 `src/storyloom/native/runtime.py`

```python
# __init__（在 self.lofter / 其它服务之后，try/except 保护，绝不因手机模块失败而拖垮桌面）
try:
    from storyloom.mobile import MobileSyncService
    self.mobile_sync: Any = MobileSyncService(self, notify=self._on_mobile_change)
except Exception:
    self.mobile_sync = None
```

- `notify` 回调从 **uvicorn 线程** 调用，必须线程安全。建议在 `NativeRuntime` 里保存一个回调（由 `NativeApplication` 设置），或直接在 `NativeRuntime` 上提供 `set_mobile_notify(callback)`；最简单可靠的做法：`NativeRuntime` 构造时 `notify=None`，在 `NativeApplication.__init__` 里 `runtime.mobile_sync.notify = self._on_mobile_change`。桌面端处理时用一次性合并刷新（类似 `after_agent_tool`）：`domain in {"articles","characters","relations","prompts","settings"}` 直接映射到 `_refresh_domain(domain)`；`"agent"` 建议刷新 articles/characters/relations/prompts 中已构建的页面；`"lofter"` 刷新 articles 与 lofter 页面（若已构建）；`"settings"` 已由 `_refresh_domain("settings")` 调 `SettingsPage.reload_from_config`。**注意**：`notify` 可能在 Tk 尚未就绪/应用关闭时被调用，回调里用 `with contextlib.suppress(Exception)` 并检查 `self.root.winfo_exists()`；也可以用 `self.root.after(0, …)` 切回主线程（tkinter 非主线程调 `after` 通常可用，更稳妥的是用 `queue.Queue` + 现有 `_drain`/`post` 机制）。
- `close()` 已由 lead 写好：`mobile = getattr(self, "mobile_sync", None); if mobile is not None: mobile.close(); self.mobile_sync = None`（无需再改）。
- `autostart`：`MobileSyncService(self)` 默认 `autostart=True` —— 若上次用户点过「开启手机同步」（`mobile_sync.json` 中 `enabled=true`），下次启动桌面时会自动恢复监听并把上次端口（或后续空闲端口）写回；不希望自动恢复就传 `autostart=False`。**建议保持默认**（用户偏好）。`enabled` 不进 config.toml。
- 若桌面 `apply_config` 重建 `NativeRuntime`（切演示/改数据目录），旧 runtime 的 `close()` 会停止旧的 `mobile_sync`；新 runtime 重新读新 `data_dir` 下的状态文件。

### 6.2 `src/storyloom/native/app.py`

```python
from .mobile import MobileSyncPage

PAGE_CLASSES = { ...原有页面..., "mobile": MobileSyncPage }
NAV_ITEMS = ( ...原有项..., ("mobile", "▢", "nav.mobile") )   # 放系统组
NAV_GROUPS = ( ..., ("nav.group.system", ("appearance", "settings", "mobile")) )  # 或你的实际分组名
```

- `NAV_ITEMS` 当前为 12 项（theme-dev 加 appearance 后）；加入 mobile 后 13 项，注意 `tests/test_native_localgen.py` 等处的 `NAV_NAMES`/数量断言需同步（lead 统一处理）。侧边栏空间不足时沿用 compact 逻辑。
- `MobileSyncPage` 使用 `self.app.root`（仅通过 Page 自身的 `clipboard_*`，不直接碰 root）和 `app.set_status/show_error`、`run_background`；`on_show()` 每次进入页面刷新状态。
- `_refresh_domain` 若要支持 `"mobile"` 域可忽略；本页面没有需要外部刷新的数据。

### 6.3 `src/storyloom/native/i18n.py`

- 按 `docs/i18n-mobile-keys.md` 加入 `nav.mobile` + 33 个 `mobile.*`（en/zh 成对）。缺键时页面显示键名，不影响功能。

### 6.4 `pyproject.toml` / 打包

- `qrcode>=7.4,<9` 已在 `[project.optional-dependencies].desktop`（我已确认，无需再加）；`Pillow` 已在 desktop extras。`pwsh` 中我已在当前 venv `pip install qrcode`（装到 8.3.1），未改 pyproject。
- `[tool.hatch.build.targets.wheel] packages = ["src/storyloom"]` 会自动带上 `storyloom/mobile/static/**`（包内非 .py 文件随包）；若构建时发现缺失，在 hatch 里加 `include`/`artifacts` 或在 `scripts/build_windows.py` 的 datas 里显式加入 `src/storyloom/mobile/static` → `storyloom/mobile/static`。
- PyInstaller：`scripts/build_windows.py` 需要把 `mobile/static` 三个 JS + CSS + HTML 作为 data 文件打包到 `storyloom/mobile/static`；`storyloom.mobile` 作为 `storyloom.native.runtime` 的延迟 import（try/except 里的 `from storyloom.mobile import MobileSyncService`）可能不会被静态分析发现 → 建议 `hiddenimports` 加 `storyloom.mobile`、`storyloom.mobile.app`、`storyloom.mobile.routes`、`storyloom.mobile.service`、`storyloom.mobile.auth`、`storyloom.mobile.constants`；`qrcode` 作为可选依赖可加 `hiddenimports=["qrcode"]`，缺失时页面自动降级。
- 便携备份 `services/backup.py`：已确认它只打包 `storyloom.db` 与 `images/` 目录，`<data_dir>/mobile_sync.json` 不会进入备份（无需额外排除）；**不要**把 data_dir 根目录整个加入备份。

### 6.5 不需要的接线

- `app.py`（旧 Web 版）、`web/**`：不改；手机端不复用旧 Web UI。
- `routes/setup.py`：不挂手机 app；手机用 `/api/mobile/llm*`。

## 7. 测试与验证

- `pytest tests/test_mobile.py tests/test_mobile_native.py -q --no-cov`：**26 项全部通过**（`test_mobile.py` 23 项 + `test_mobile_native.py` 3 项，2027-01-03 实测）。
- 相关回归（同日实测 126 项通过）：`tests/test_agent.py`、`tests/test_agent_providers.py`、`tests/test_agent_routes.py`、`tests/test_agent_tools_extra.py`、`tests/test_promptlab.py`、`tests/test_web_characters.py`、`tests/test_web_relations_frontend.py`、`tests/test_native.py`。共享文件（`services/agent.py`、`routes/agent.py`、`routes/promptlab.py`）的改动保持原行为：`disabled_tools` 默认空、`allow_image_generation` 默认 True。
- `ruff check` 新代码：通过（`All checks passed!`；含 `# ruff: noqa: RUF001` 于含中文文案的 `mobile/app.py`、`mobile/routes.py`、`mobile/service.py` 以及两个测试文件；`native/mobile.py` 无中文标点）。
- 端到端（真实 HTTP，非 TestClient；127.0.0.1 临时端口、短时运行）：`tests/test_mobile.py::test_service_start_stop_roundtrip` 与 `tests/test_mobile_native.py::test_mobile_page_starts_and_stops_real_server` 实际启动 uvicorn 守护线程，经真实 HTTP 访问 `/api/mobile/ping`（200）、`/api/mobile/info`（401/200）、`/m/?token=…`（200 HTML），停止后连接失败；`test_service_skips_busy_port` 验证 127.0.0.1 上被占用的端口会被跳过；`test_service_token_rotation_restarts_when_running` 验证运行中轮换令牌后旧令牌 401、新令牌 200。
- **无头浏览器实测**（headless Edge，无可见窗口、无截图；脚本在 `.work/v3/mobile/e2e_browser.py`，不随包发布）：390×844 视口、真实 mobile 服务（127.0.0.1 临时端口）+ demo 数据，依次完成：打开文章库（1 篇 seed 文章）→ 打开文章编辑并输入 → 自动保存落库并显示「已保存」→ 返回；AI 写作流式输出并出现「生成完成」；AI 助手新建会话、发送「你好」收到演示回复；角色新建（含 appearance/outfit）保存成功并落入数据库；提示词工坊生成提示词（`create_image=0`、页面无"生成图片"按钮）；AI 接入设置页、老福特页（真实 `LofterService.status()`，未登录、未触发登录）、关系网、风格模板、配对与连接页均正常渲染；错误令牌打开时进入配对页。全程 `pageerror=[]`、`console errors=[]`。
- 修复记录：无头加载时发现 `views-more.js` 一处语法错误（`]` 误写为 `)` 的对应位置），修复后重新验证通过；并补充了 `views-more.js` 中设置页 Base URL 省略协议时自动补全（本地地址补 `http`，其余补 `https`）。
- **未做**：真实手机访问（当前环境无第二台设备/无手机浏览器）；防火墙弹窗；真实局域网路由器/AP 隔离环境；有头老福特登录/发布（由 lofter-dev 负责，本模块只测假服务转发与错误映射，真实 `LofterService` 的 status 已验证可调用）。

## 8. 已知限制与注意事项

- **真实手机访问未验证**：只能在本机 127.0.0.1 上验证 HTTP 行为；`lan_ips()` 返回本机局域网地址（测试里只读不连）。手机需与电脑同网段，Windows 防火墙需放行专用网络；路由器 AP 隔离/访客网络会导致连不上（页面有提示）。
- **HTTP 明文**：局域网内为 HTTP（非 HTTPS），适用于受信任的家庭/个人网络；不要把端口映射到公网。令牌等同密码，二维码/URL 含令牌，注意不要截图外传。
- **单用户单会话**：手机与电脑共用 SQLite 和配置，桌面端持有的内存状态（打开的编辑器、设置页输入）不会实时感知手机改动，只在 `notify` 时刷新页面；文章同时编辑时是"后写覆盖"（last-write-wins）。
- **老福特**：手机端只触发，真正操作依赖电脑端 `runtime.lofter`（Playwright + Edge/Chrome）；登录需在电脑上手动完成（`open_login` 最长 5 分钟，后台线程）；发布仅支持「文字」弹窗（`kind=text`），长文章/合集不支持（由 `prepare_publish` 拒绝并返回 422 中文说明）；手机端会等同步结果（最长约 5 分钟），期间请保持页面在前台。
- **AI 服装设定**：手机端请求同步等待（最长约 4 分钟，服务层 `OUTFIT_TIMEOUT_SECONDS=240`）；参考图在手机端被压缩到长边 1600px JPEG（PNG 透明背景变白），若需原图细节请用电脑端。演示模式强制离线（`use_web` 被忽略）。返回的 `uncertainties` 可能包含"未真正分析参考图"等说明。
- **AI 写作/助手**：流式依赖反向代理/设备不缓冲（uvicorn 直连正常）；手机锁屏/切后台可能中断 fetch（服务端会收到断开并停止生成）；助手工具对文章的写操作通过 `notify("agent")` 通知桌面，需要 lead 在桌面端处理该域（见 §6.1）。
- **角色表单不自动保存**：与文章不同，角色表单为显式保存（底部「保存角色」按钮 + 未保存徽标 + beforeunload 提醒）；离开页面/切 Tab 不会拦截确认（避免移动端弹窗困扰），请提醒用户先保存。
- **文章富文本**：手机端不提供加粗/颜色/插图等富文本工具栏；编辑富文本时显示原始标记并提示，提供显式"转为纯文本编辑"。图片只读展示，不能从手机插入新图片（避免引入写图片的接口/路径）。
- **简繁/语言**：手机界面为中文；不读取桌面 `app.language`。
- **状态文件**：`mobile_sync.json` 权限在 Windows 上无法像 POSIX 那样强制 0600（依赖用户目录 ACL）；不过令牌本身随机且仅在本机；`enabled=true` 时下次启动会自动恢复监听（如不希望，传 `autostart=False`）。
- **端口变化**：首选端口被占用时自动改用后续端口，已配对手机上的旧书签（含旧端口）需重新扫码/改端口；桌面页会显示实际端口与新的二维码。
- **`routes.promptlab.generate` 的 `create_image` 语义**：手机 app 强制 False；旧 Web/桌面 app 仍按 payload 行为不变（`app.state.allow_image_generation` 默认 True）。
- **未安装 `qrcode`/Pillow**：桌面「手机同步」页仍显示地址与令牌，只是不显示二维码并提示原因；手机端不受影响。
