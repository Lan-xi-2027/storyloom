# StoryLoom

**本地优先写作工作台：带富文本编辑器（字体颜色、标红、高亮、插入图片）与自动保存的文章库、AI 续写/改写、可读写文章并直接出图的创作 Agent、从文章提取的角色档案（长相与服装分开）、正面/负面/风格三联生图提示词工坊、按本机配置推荐并接入 ComfyUI 的「本地生图」部署助手，以及老福特（LOFTER）草稿转录与发布、高度自定义的外观主题和同一 Wi-Fi 下的手机版局域网同步（手机端不提供生图）。英文提示词为准、中文可选对照，支持自建风格模板，也可选择本地或 API 生图后端。无账号、无遥测。**

[English](README.md) · MIT 许可证 · Python 3.10+ · FastAPI + SQLite + 原生 HTML/CSS/JS

> v3.0.0：新增老福特接入（登录、草稿箱转录、文字弹窗发布）、编辑器自动保存、角色「长相」字段、高度自定义外观（分元素配色、静态/动态背景、磨砂玻璃）与手机版局域网同步（手机端无生图）。桌面软件默认不开启任何监听；只有你在「手机同步」页点击开启后才会在局域网提供带配对令牌的服务，请只在信任的网络中使用。

![StoryLoom 1.0 富文本文章编辑器](docs/screenshot.png)

![StoryLoom 2.0 本地生图部署助手](docs/screenshot-localgen.png)

## 功能

- 文章库与富文本编辑器：新建、搜索、阅读、编辑、章节管理；支持粘贴文本、Markdown、TXT、DOCX/DOCM 的单篇与批量导入，无需额外安装依赖。桌面端编辑器支持字体颜色、一键标红、高亮、加粗/斜体/下划线、清除格式、查找替换、从本地或图片库内嵌图片、字数/字符/图片统计、字号缩放与未保存修改保护。**自动保存**：打字停顿约 0.9 秒、连续输入最多 5 秒、切换文章/页面或关闭窗口时自动落盘；未命名新稿在首次保存时自动建档，失败只在状态栏提示、不弹窗且保留编辑内容。
- **老福特（LOFTER）接入（桌面版 3.0 新增）：** 左侧新增「老福特」页，通过 Playwright 驱动本机浏览器（Edge/Chrome，独立配置目录）完成登录——不保存密码、不绕过验证码。登录后可读取草稿箱并多选一键转录到文章库（按 `platform_links` 幂等，重复导入不会产生副本），也可把文章发布到老福特的文字弹窗：仅预填（推荐，由你在浏览器里确认发布）、存为草稿、或自动发布并校验结果。发布前会展示限制与注意事项；图片不会自动上传到老福特图床，正文中以 `[图片]` 占位。仅支持文字弹窗（`#publish=text`），长文章/长篇连载章节尚未自动化；失败时可在诊断目录查看脱敏的 `latest.json`（不含 Cookie/Token）。
- **角色「长相」字段（3.0 新增）：** 角色档案新增「长相（五官·发型·体型）」——只写面部、发型、瞳色、肤色、体型、年龄感与体态，禁止混入服装；「服装设定」只写穿戴。两者在桌面端为独立标签页，AI 提取、AI 服装设定、写作引用与提示词工坊都会分别带入长相与服装，生图提示词明确要求两者一致且不混写。
- **外观高度自定义（桌面版 3.0 新增）：** 左侧新增「外观」页——42 个独立颜色令牌（逐元素取色器 + 十六进制输入 + 单项/全部恢复）、6 套预设（含「星夜」）、背景（纯色 / 双色渐变与角度 / 本地图片 / 动态极光·流光·星尘，可调速度与暂停）、磨砂玻璃强度，实时预览并持久化到数据目录。Tk 没有逐控件透明，玻璃效果用从背景取色的面板混色近似；壁纸在窗口边距和外观页预览中直接可见。
- **手机版局域网同步（桌面版 3.0 新增）：** 左侧「手机同步」页一键开关局域网服务（后台线程中的 uvicorn，默认端口 8787，被占用自动顺延），显示局域网地址、配对令牌与二维码（缺少 qrcode/Pillow 时可复制地址），并说明 Wi-Fi、防火墙、AP 隔离与安全要求。同一 Wi-Fi 下的手机用浏览器扫码配对后即可使用：文章库、阅读与纯文本编辑（自动保存）、AI 写作流式、AI 助手（工具调用）、角色档案（长相/服装分卡、AI 提取、AI 整理合并、AI 服装设定最多 6 张参考图）、关系网、提示词工坊（只写提示词）、风格模板、AI 接入设置、老福特。手机与电脑共用同一份数据库，改动会立即刷新到桌面端。**手机端不提供生图、本地生图、图片库与备份**；手机上的 AI 助手隐藏并拒绝 6 个生图/本地生图工具，提示词工坊强制 `create_image=false`。
- AI 写作：通过 OpenAI 兼容或 Anthropic 接口续写/改写，SSE 流式输出，可随时中断；可多选角色档案或用 `@名字` 在写作时引用。
- AI 创作助手（Agent）：桌面版与 Web 版新增对话页。它能自主调用工具：搜索/阅读/新建/修改文章与章节、新建或修改角色档案与关系、把段落转成双语生图提示词并直接调用已配置的 ComfyUI/A1111 后端出图，也能体检本机硬件、推荐并下载本地生图模型、接入并测试 ComfyUI 后端。修改成功后桌面端会自动刷新受影响的页面。会话自动保存，工具调用与生成的图片实时显示在对话里；支持带工具调用的 OpenAI 兼容 / Anthropic 模型，也提供确定性的离线演示链路。
- 角色档案：用已配置的模型从一篇文章、多篇勾选文章或全部文章里批量提取详细角色档案（年龄、性别、外貌、服装设定、性格、背景、关系、常用语、说话风格等），可手动编辑；写作页一键带入提示。
- 关系网：桌面版与 Web 版新增「关系网」页，用可交互的图形展示角色之间带标签的关系，可手动添加/修改/删除，也可让 AI 根据角色档案识别关系（AI 关系会整体刷新，手动关系保留）。
- AI 整理角色：一键让 AI 审查全部角色档案并给出重复/别名合并建议（例如阿绫 → 乐正绫、天依 → 洛天依），先展示每组理由再由你确认；明确区分乐正绫与洛天依、蓝晞/蓝晓/蓝汐等不同人物，允许联网查询简单的角色昵称资料（可关闭）。
- AI 服装设定：桌面版角色档案新增「服装设定」字段与「AI 服装设定」弹窗——上传最多 6 张参考图片（JPG/PNG/WebP/GIF/BMP），可让 AI 自动联网检索角色服装资料（可关闭），并可填写补充要求；模型先分析图片、规划搜索词并查看联网结果，再生成分点服装设定（整体风格、头部、上装、下装、鞋袜、配饰道具、配色材质）与不确定项。结果可先预览修改，点击「填入并保存」即写入「服装设定」字段并保存角色档案，也能查看用到的搜索词与摘要；写作与生图引用角色档案时会一并带入。
- 模型快捷接入（桌面版）：本地（Ollama、LM Studio、llama.cpp）与商用（OpenAI、DeepSeek、Moonshot、OpenRouter、硅基流动、阿里百炼、智谱 GLM、Anthropic）预设，一键拉取模型列表，Windows 上 DPAPI 加密保存 API Key。
- 提示词工坊：一次生成多个镜头的长篇幅、专业级提示词（构图、镜头、人物外观与服装、场景、光影、色调与风格），自动依据原文并带入出现角色的档案保持人物一致；严格 JSON 校验，解析失败自动修复重试一次。
- 三联编辑：正面、负面、风格独立编辑；保留 `(tag:1.2)` 权重、标签去重，超长仅警告不截断。
- 双语工作流：英文用于生图，中文仅供对照，可隐藏或在导出时排除。
- 风格模板：内置六个通用风格（含「暖光夜话」——暖灯室内夜景的日系插画），支持自建 YAML/JSON 模板。
- 生图后端：仅提示词、ComfyUI、A1111 兼容服务（含 Forge、SD.Next）以及 OpenAI 兼容图像 API；自动探测本机正在运行的 ComfyUI/A1111；后台队列、失败重试、历史元数据。
- 本地生图部署助手（桌面版 2.0 新增）：新增「本地生图」页，四步完成本机部署——检测 GPU/显存/内存/CPU/磁盘；从内置的 7 个已核实模型中推荐这台电脑能运行的最好模型，并列出其余选项与不兼容原因；一键后台下载（4–17 GB，断点续传、hf-mirror 与本地代理回退、进度/速度/剩余时间/取消、SHA-256 校验，始终提供手动下载链接）；自动发现本机 ComfyUI 安装、启动服务、写入模型与工作流配置，自检并测试出图。只接受内置目录模型与已发现的 ComfyUI 安装，不接受任意 URL、路径或命令。
- 可移植备份：数据库、图片和脱敏配置打包为 ZIP；校验后恢复，自动保留恢复点。
- 离线 demo：通用虚构文章与本地假提供器，无 Key、无外网请求即可体验。
- 无 Node 构建链、无 CDN、无在线字体、无账号、无统计、无自动更新。
- 桌面端体验：角色档案每个标签页都能上下滚动，页面首次打开时才构建，列表查询不再读取文章正文，流式文字与关系图重绘会合并刷新，编辑器工具栏会随窗口宽度自动换行，界面更跟手。

## 30 秒快速开始

### Windows 桌面软件（无需 Python）

1. 下载并解压 [`StoryLoom-3.0.0-windows-x64-portable.zip`](https://github.com/Lan-xi-2027/storyloom/releases/download/v3.0.0/StoryLoom-3.0.0-windows-x64-portable.zip)。
2. 双击 `StoryLoom.exe`，整个 `StoryLoom` 文件夹需要一起保留。
3. 文章库会直接打开；如需免 Key 体验，选择“设置 → 使用离线演示”，或选择服务预设、拉取模型列表、填写并保存一次 API Key。想在本机出图，打开左侧「本地生图」页即可体检、推荐、下载并接入 ComfyUI。想用手机访问，打开左侧「手机同步」页点击开启、用手机扫码即可（见下文「手机版」）。

这是 Windows 10/11 x64 原生免安装版，使用 Tk 桌面控件，默认不启动任何网页服务、不打开浏览器，也不依赖 WebView2 或 Node；只有你在「手机同步」页手动开启后，才会在局域网内启动带配对令牌的手机版服务（默认关闭，手机端不提供生图）。关闭窗口会结束后台任务并退出。配置、文章、角色档案和图片位于 `%LOCALAPPDATA%\StoryLoom`；演示数据单独放在 `demo-data`，不会覆盖正式数据。在设置页填写的 API Key 会用 Windows DPAPI 加密保存在 `%LOCALAPPDATA%\StoryLoom\credentials.json`，不会写进 `config.toml` 或备份。移动 EXE 或解压目录不影响数据。未签名程序可能触发 SmartScreen，请只运行可信来源的构建，发布者可按 `docs/DESKTOP.md` 自行构建。

### 源码离线体验

```bash
git clone https://github.com/Lan-xi-2027/storyloom.git
cd storyloom
uv sync
uv run storyloom demo
```

打开 <http://127.0.0.1:8765>。demo 的续写、提示词和带标识的 SVG 占位图都在本地生成，不请求外网。

### pip

```bash
python -m venv .venv
# Windows：.venv\Scripts\activate
# macOS/Linux：source .venv/bin/activate
python -m pip install -e .
storyloom demo
```

DOCX/DOCM 导入无需额外安装；旧版 `.doc` 请先在 Word 中另存为 `.docx`。

### 启动脚本

```text
Windows：       scripts\start.bat demo
macOS/Linux：   sh scripts/start.sh demo
```

脚本在没有 `.venv` 时创建环境并安装项目。Windows 脚本会打开浏览器；Unix 脚本启动后请打开输出的本地地址。

### 配置真实服务

不带 `demo` 运行 `storyloom`。无配置时进入首次向导，依次选择语言、LLM 后端和模型，可选配置生图；测试 LLM 成功后保存。也可以手动配置：

```bash
cp config.example.toml config.toml
# 编辑 config.toml，填写 base_url 与 model。
export STORYLOOM_LLM_API_KEY='你的密钥'  # Windows 请使用对应的环境变量命令。
storyloom
```

不要把密钥值写进 `config.toml` 或 `extra_headers`。

## 配置

查找顺序：

1. `STORYLOOM_CONFIG` 环境变量指定的文件
2. `./config.toml`
3. `~/.config/storyloom/config.toml`
4. 都没有：打开 `/setup` 向导

当前目录 `.env` 用于加载环境变量。真实 `config.toml`、`.env`、`data/` 均已 gitignore。密钥只通过 `api_key_env` 指定变量名。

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
model = "你选择的模型" # 不强制默认模型。
api_key_env = "STORYLOOM_LLM_API_KEY"

[image]
provider = "none" # none | comfyui | a1111 | openai
```

完整字段、注释和工作流 bindings 见 [`config.example.toml`](config.example.toml)。配置错误会指出字段、原因和脱敏后的当前值。

### LLM 后端

| 预设/提供方 | 常见 Base URL | 说明 |
|---|---|---|
| OpenAI | `https://api.openai.com` | 填写账号可用的模型。 |
| Moonshot | `https://api.moonshot.cn` | OpenAI 兼容 chat。 |
| DeepSeek | `https://api.deepseek.com` | OpenAI 兼容 chat。 |
| OpenRouter | `https://openrouter.ai/api` | 可用模型因账号而异。 |
| 硅基流动 SiliconFlow | `https://api.siliconflow.cn` | OpenAI 兼容；可用模型因账号而异。 |
| 阿里百炼 DashScope | `https://dashscope.aliyuncs.com/compatible-mode` | OpenAI 兼容的 compatible-mode 端点。 |
| 智谱 GLM | `https://open.bigmodel.cn/api/paas/v4` | OpenAI 兼容；聊天路径 `/chat/completions`。 |
| Ollama | `http://127.0.0.1:11434` | 使用其 OpenAI 兼容端点。 |
| llama.cpp | `http://127.0.0.1:8080` | 使用服务提供的兼容端点。 |
| LM Studio | `http://127.0.0.1:1234` | 使用本地服务兼容端点。 |
| 自定义 OpenAI 兼容 | 用户指定 | 设置 base URL、chat path、可选认证头和非敏感 extra headers。 |
| Anthropic | `https://api.anthropic.com` | Messages API 与 `x-api-key`。 |

**小艺Work** 如果提供自定义 OpenAI 兼容代理，可通过自定义 `base_url` 和 `chat_path` 接入。**这只是通用兼容性示例，不是官方集成、背书、默认后端或内置组件。** 项目不附带任何个人代理地址或端口。

只有明确点击测试、生成或连接时，内容才会发送到用户配置的端点；选择预设本身不会发起后台请求。

### 生图后端

| 后端 | 连通性 | 生成流程 |
|---|---|---|
| `none` | 无需外部服务 | 默认仅提示词；开启 `auto_detect`（默认开启）时会自动探测本机 ComfyUI/A1111 并启用。 |
| ComfyUI | `GET /system_stats` | `POST /prompt`，轮询 `/history/{id}`，通过 `/view` 下载。 |
| A1111 | `GET /sdapi/v1/options` | `POST /sdapi/v1/txt2img`，面向兼容 Forge/SD.Next。 |
| `openai` | `GET /v1/models` | `POST /v1/images/generations`，兼容本地或托管的 OpenAI 图像 API。 |

ComfyUI 可直接用你已有的工作流，**不需要为 StoryLoom 重做**：在 ComfyUI 里保存的 UI 格式 JSON（含 `nodes`/`links`）或 API 格式 JSON 都可以。提示词、负面词、seed、宽高会自动从常见节点（`KSampler`、`CLIPTextEncode`、`EmptyLatentImage`、Flux 的 `BasicGuider`/`SamplerCustomAdvanced` 等）识别；模型留空时会自动使用本机第一个 checkpoint，也可以显式指定 `model`。项目附带的 `presets/workflows/sdxl_txt2img.json` 只是可直接运行的通用模板：

```toml
[image]
provider = "comfyui"
base_url = "http://127.0.0.1:8188"
api_prefix = "" # 仅当服务使用该前缀时设为 "api"。
workflow = "D:/ComfyUI/workflows/my-workflow.json" # UI 或 API 格式均可。
model = "" # 可留空自动匹配本地模型；也可写 checkpoint 文件名。
# bindings = {} # 一般无需填写；自动识别失败时才用 NODE.INPUT 手动指定。
```

自动识别会沿 `positive`/`negative` 连线找到文本节点，Flux 等只有正向提示词的工作流不会强行绑定负面词。工作流里仍写着 `YOUR_MODEL.safetensors` 时，会自动替换为本机已安装的模型（`/models/checkpoints` 或节点定义列表）。A1111 可用 `model` 指定 checkpoint（`override_settings`）；OpenAI 兼容后端可用 `STORYLOOM_IMAGE_API_KEY` 环境变量提供密钥。A1111 支持 steps、CFG、sampler、seed、宽高；预设画幅为 1024×1024、832×1216、1216×832。

在桌面版「设置 → 生图服务」里可以直接填后端地址、浏览选择工作流 JSON、填写模型（可留空）、勾选「自动探测本机生图后端」，并单独点击「测试生图后端」。后端为 `none` 且 `auto_detect = true` 时，StoryLoom 会在启动和生图前探测 `127.0.0.1:8188`（ComfyUI）与 `127.0.0.1:7860`（A1111/Forge/SD.Next），自动启用第一个可用的后端并写回 `config.toml`；设为 `auto_detect = false` 可彻底关闭生图。

### 本地生图部署助手（v2.0 新增）

桌面版左侧新增「本地生图」页，按本机配置把本地生图从零跑通，固定四步：

1. **体检**：自动读取 GPU 名称、显存、内存、CPU 与目标磁盘的可用空间；如果本机 ComfyUI 正在运行，会用它的 `/system_stats` 校准显存与内存。
2. **推荐**：从内置的 7 个已核实模型里，按「能流畅运行 / 能运行 / 显存或内存不足 / 磁盘不足 / 仅 CPU」逐项评估，推荐这台电脑能运行的质量最高的模型（例如 8 GB 显存 → Animagine XL 4.0 Opt，12 GB → FLUX.1 schnell，16 GB → FLUX.1 dev），同时列出其余模型与不兼容原因。
3. **下载**：一键下载到本机 ComfyUI 的 `models/checkpoints`（未安装 ComfyUI 时放到 `data_dir/models/checkpoints`），显示进度、速度与剩余时间，可取消并按 `.part` 断点续传；服务器忽略 Range 时自动从头重下；完成后按目录大小与 SHA-256 校验。始终保留「打开下载页 / 复制下载链接」的手动方式，也可以自行指定下载目录。
4. **接入与调试**：发现本机的 ComfyUI 安装（便携版与桌面版），一键启动服务、写入模型与工作流配置并保存到 `config.toml`，然后自检配置、服务、工作流绑定和 checkpoint，最后用该模型渲染一张测试图并显示缩略图。

| 模型 | 文件 | 显存（最低/推荐） | 内存（最低/推荐） | 下载 | 许可证 |
|---|---|---|---|---|---|
| Stable Diffusion 1.5 | `v1-5-pruned-emaonly.safetensors` | 4 / 6 GB | 8 / 12 GB | 4.3 GB | CreativeML OpenRAIL-M |
| SDXL Base 1.0 | `sd_xl_base_1.0.safetensors` | 6 / 8 GB | 16 / 24 GB | 6.9 GB | OpenRAIL++-M |
| Animagine XL 4.0 Opt | `animagine-xl-4.0-opt.safetensors` | 6 / 8 GB | 16 / 24 GB | 6.9 GB | OpenRAIL++-M |
| Illustrious-XL v1.1 | `Illustrious-XL-v1.1.safetensors` | 6 / 8 GB | 16 / 24 GB | 6.9 GB | SDXL license |
| SD 3.5 Large FP8 | `sd3.5_large_fp8_scaled.safetensors` | 12 / 16 GB | 24 / 32 GB | 14.9 GB | Stability AI Community License |
| FLUX.1 schnell FP8 | `flux1-schnell-fp8.safetensors` | 12 / 16 GB | 24 / 32 GB | 17.2 GB | Apache-2.0 |
| FLUX.1 dev FP8 | `flux1-dev-fp8.safetensors` | 16 / 24 GB | 32 / 48 GB | 17.2 GB | FLUX.1 [dev] Non-Commercial License |

下载依次尝试 Hugging Face 直连、同一路径的 hf-mirror.com，以及从 Windows 系统代理 / PAC 设置读取的本地代理候选；不接受任意 URL，代理只来自系统设置。下载器只接受内置目录中的模型 id；不完整的 `.part` 永远不会被当作已安装。

AI 助手也能完成同一套流程：`inspect_local_image_environment`（体检 + 推荐）、`download_local_image_model`（开始 / 查询 / 取消后台下载）、`setup_local_image_backend`（接入并保存 ComfyUI 后端，模型未下载完会提示先下载）、`test_local_image_generation`（自检并测试出图）。接入会写入桌面配置；离线演示工作区不会保存真实设置。

### 老福特（LOFTER）接入（v3.0 新增）

左侧「老福特」页通过 Playwright 驱动你本机的 Edge/Chrome（独立配置目录，留在数据目录中）打开老福特官方登录页；登录检测基于页面与登录接口的多重信号，不保存密码、不绕过验证码。

- **草稿箱转录：** 读取草稿列表（标题、更新时间、类型、字数），多选后一键转录到文章库，逐条显示进度与结果；已导入过的草稿按 `platform_links` 幂等跳过，不会重复建档。
- **发布：** 选择文章、章节、标题（上限 50 字）、标签与模式——仅预填（推荐，软件填好标题正文标签，由你在浏览器里确认发布）、存为草稿、或自动发布并校验结果。长文章与长篇连载章节尚未自动化；含图片的文章不会上传图片，正文以 `[图片]` 占位，自动/草稿模式默认被阻止，除非明确允许占位符。
- **诊断：** 失败时在数据目录的诊断文件夹写入脱敏的 `latest.json`（不含 Cookie/Token）；浏览器配置目录包含登录态，属于敏感数据，不纳入便携备份。

老福特没有公开 API，登录页与草稿箱页面随时可能改版，部分步骤依赖启发式识别；首次真实使用若某一步失败，请打开诊断目录反馈。

### 手机版（v3.0 新增）

「手机同步」页负责开关与配对：默认关闭，点击「开启手机同步」后才会启动局域网服务（uvicorn 后台线程，默认端口 8787，被占用自动顺延），页面显示手机访问地址、配对令牌与二维码。用手机相机扫码即可打开手机版；令牌保存在 `data/mobile_sync.json`（不纳入便携备份），每次请求都要携带，重新生成后旧手机立即失效。

手机浏览器里的界面是移动端单页应用（无 CDN、无外链）：文章库、阅读与纯文本编辑（自动保存、富文本只读渲染）、AI 写作流式、AI 助手（工具调用、会话、文章上下文）、角色档案（长相/服装分卡、AI 提取与批量提取、AI 整理合并、AI 服装设定最多 6 张参考图与联网开关）、关系网、提示词工坊（只写提示词，无生图按钮）、风格模板、AI 接入设置、老福特（登录需在电脑上完成）、配对与连接。文章与角色等改动会立即刷新到桌面端，反之亦然——电脑和手机共用同一份数据库与 AI 配置。

**手机端不提供：** 生图、本地生图、图片库、首次设置向导、便携备份。AI 助手的生图类工具（`generate_images`、`list_images`、本地生图体检/下载/接入/测试）在手机端被隐藏并在服务端拒绝；提示词工坊在手机端强制 `create_image=false`。

安全边界：手机版只接受私网/回环客户端（公网地址即使带正确令牌也会 403），除 `GET /api/mobile/ping` 与静态页面外都必须带配对令牌（`X-StoryLoom-Token` 请求头或 `?token=` 查询参数，恒定时间比较）。局域网为 HTTP 明文，请只在信任的 Wi-Fi 使用；路由器开启 AP 隔离或使用访客网络时手机无法访问电脑；首次开启时 Windows 防火墙可能询问，请允许专用网络。更多细节见 [`docs/MOBILE.md`](docs/MOBILE.md)。

### 外观自定义（v3.0 新增）

「外观」页提供 42 个独立颜色令牌、6 套预设、背景（纯色 / 双色渐变 + 角度 / 本地图片 / 动态极光·流光·星尘 + 速度与暂停）、磨砂玻璃开关与强度，所有改动实时预览并保存到数据目录。恢复默认可一键还原。主题设置按工作区（正式数据 / 演示数据）分别保存。

## 提示词工坊

1. 粘贴文章、章节或片段并选择风格模板。
2. 选择画面数量和画幅；只有配置后端后才开启直接出图。
3. LLM 返回带原文引用、英文三联、中文对照和备注的镜头 JSON。
4. 编辑字段后，最终正面按 `style_en + positive_en` 拼装、去重并保留权重。
5. 分项复制，或整批导出 JSON/CSV/TXT；可选择只导英文。
6. 将镜头送入生图队列，在图片库查看 seed、后端、模型、耗时和失败原因。

超长仅提示，不强制截断；中文对照不会送入生图后端。

## AI 创作助手（Agent）

在桌面版或 Web 版打开「AI 创作助手」，可选一篇文章作为上下文，然后用自然语言说你想做什么——例如「给这一章续写下一段」或「给这段文字配两张插画」。助手会用你配置的模型运行工具调用循环：

- **写作工具：** 搜索/列出/阅读文章；新建或修改文章；增改章节。读取类工具随时可用，写入类工具只在你明确要求改动时使用，并会在回复里说明改了什么。
- **角色工具：** 列出角色档案、查看关系网、获取风格模板，保证人物姓名与设定一致。
- **生图工具：** `draft_image_prompts` 把段落转成提示词工坊格式的双语提示词条目；`generate_images` 把选中的条目提交给已配置的 ComfyUI/A1111 后端并写入图片库。没有配置生图后端时仍会给出提示词并说明原因；`list_images` 可查最近结果。
- **其他工具：** 只有模型判断需要联网资料时才会调用 `web_search` 获取公开网页摘要。

每轮通过 SSE 流式返回文本与工具事件（`delta`、`tool_call`、`tool_result`、`error`、`cancelled`、`done`）。会话保存在本地，可重新打开历史会话，查看每次工具调用、结果和生成的图片缩略图。模型需支持函数调用（OpenAI 兼容的 `tools`，或 Anthropic Messages API 的 tools）。离线演示模式下说「给这篇文章配一张插画」，会走一条确定性链路：列文章 → 读文章 → 选风格 → 生成两条提示词 → 渲染两张本地 SVG 图片 → 总结。

Agent API：`GET/POST /api/agent/sessions`、`GET/DELETE /api/agent/sessions/{id}`、`POST /api/agent/sessions/{id}/messages`（SSE）。工具调用复用其他页面相同的本地服务；除你配置的 LLM、配置的生图后端或显式 `web_search` 外不会向外发送数据。

## 数据、隐私与安全

- 文章、提示词历史、任务、设置、生成图片、数据库迁移与备份均在 `data_dir`（默认 `./data`）。
- 无遥测、使用统计、账号系统、跟踪像素或自动更新检查。
- **只有你明确配置的 API 会收到你主动提交的内容。** demo 不调用外部 API。
- 浏览器/CLI 模式默认仅绑定 `127.0.0.1`，改为其他地址会显示警告，且没有登录认证，面向可信本机单用户。桌面版默认不监听任何端口；只有开启「手机同步」后才在同一局域网内监听，并强制私网客户端 + 配对令牌，手机端不提供生图与备份，使用明文 HTTP，请只在信任的网络开启。
- API Key 不会出现在浏览器设置响应、示例配置、provider 错误或备份配置中。桌面版在设置页填写的密钥会用 Windows DPAPI 加密保存在 `%LOCALAPPDATA%\StoryLoom\credentials.json`。不要把密钥放进源码、截图、Issue 或共享的命令历史。
- Markdown 原始 HTML 转义；图片与归档路径穿越校验；导入和归档有大小限制。
- 迁移和恢复前会保留数据库快照，位于 `data/backups/`。

漏洞报告和暴露说明见 [`SECURITY.md`](SECURITY.md)。

## CLI 与诊断

```bash
storyloom          # 启动并打开 http://127.0.0.1:8765
storyloom doctor   # Python、端口、data 写权限、LLM 与生图连通性
storyloom demo     # 通用虚构数据与本地假提供器，无需 Key
```

`doctor` 不打印 API Key 或上游响应正文；认证、地址/模型、限流、超时和连接失败均有可读提示。

## 开发与贡献

```bash
uv sync --extra dev
uv run ruff check src tests
uv run ruff format --check src tests
uv run pytest
uv run python -m build
```

测试全部使用本地假 HTTP transport/server，不调用真实付费 API。总 Python 覆盖率门槛为 70%，提示词拼装、生成和数据库核心路径有直接测试。CI 矩阵为 Ubuntu/Windows × Python 3.10/3.12。

欢迎贡献通用风格模板、文档、测试和 provider。请阅读 [`CONTRIBUTING.md`](CONTRIBUTING.md)、[行为准则](CODE_OF_CONDUCT.md) 和 [更新日志](CHANGELOG.md)。

## FAQ

**没有 Key 能用吗？**  
可以，`storyloom demo` 可完整体验本地演示。真实 AI 写作和模型生图需要你自己的兼容服务。

**内置 Ollama、ComfyUI 或模型吗？**  
不内置运行环境，也不随包分发权重；StoryLoom 仍是你自行安装的服务的客户端。v2.0 的「本地生图」页内置 7 个开源模型的已核实目录，可在你确认后下载到本机，并帮助启动、接入已安装的 ComfyUI。

**为什么不给默认模型名？**  
不同服务和账号的模型不同。预设只给 endpoint，模型由用户填写。

**数据在哪里？**  
配置的 `data_dir`，通常为 `./data`。不会提交到 Git；完整备份由用户主动导出。

**能用于局域网吗？**  
桌面版可以通过「手机同步」页在同一 Wi-Fi 下用手机浏览器访问（私网地址 + 配对令牌，默认关闭，手机端不提供生图与备份）。浏览器/CLI 模式默认只监听本机；把它暴露到局域网前请自行承担风险，并配合防火墙/反向代理控制。不要在公共 Wi-Fi 或不可信网络开启手机同步——手机版链路是明文 HTTP。

**为什么英文为准？**  
许多生图服务对英文 tag 提示词更稳定；中文用于核对，但不会送入生图后端。

## 路线图

后续候选方向（非承诺）：更便利的章节组织、provider 能力、可访问性检查、桌面安装器与可选代码签名。Docker 为可选项，不是当前版本必需。

## 许可证

MIT，见 [`LICENSE`](LICENSE)。Copyright (c) 2026 **Lan-xi-2027**。发布 fork 前请替换为你自己的作者署名与仓库 URL。
