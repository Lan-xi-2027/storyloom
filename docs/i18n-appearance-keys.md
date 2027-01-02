# StoryLoom v3.0 外观主题 i18n 键清单 / Appearance i18n keys

> 由 `src/storyloom/native/i18n.py` 的 `TEXT` 表自动汇总（键已全部由 lead 补全，本文件只作清单与对照）。
> 代码里通过 `self.t(key)` / `app.t(key)` 读取；`TEXT` 值为 `(英文, 中文)`。

- 键总数：98（含 `nav.appearance`）
- 令牌：42 个；分组：6 个；预设：6 个

| 键 | English | 中文 |
|---|---|---|
| `nav.appearance` | Appearance | 外观 |
| `appearance.subtitle` | Pick colours, a background and frosted glass — every change previews live. | 自由选择颜色、背景和磨砂玻璃，所有改动实时预览。 |
| `appearance.autoSaved` | Saved automatically | 已自动保存 |
| `appearance.backgroundHint` | Pick a static background (solid colour, gradient or a photo) or a moving one. With frosted glass on, panels take their tint from this background. | 可选静态背景（纯色、渐变或图片）或动态背景。开启磨砂玻璃后，面板颜色会从背景取色。 |
| `appearance.bg.angle` | Gradient angle | 渐变角度 |
| `appearance.bg.clearImage` | Remove image | 移除图片 |
| `appearance.bg.dynamic` | Dynamic | 动态 |
| `appearance.bg.dynamicHint` | Motion is drawn behind the frosted panels and panels gently follow its colours. Lower the speed if you want it calmer. | 动态效果绘制在磨砂面板之后，面板颜色会缓缓跟随变化；觉得晃眼可调低速度。 |
| `appearance.bg.dynamicStyle` | Animation style | 动态样式 |
| `appearance.bg.gradient` | Gradient | 渐变 |
| `appearance.bg.image` | Image | 图片 |
| `appearance.bg.imageFailed` | Could not use that image: {detail} | 无法使用该图片：{detail} |
| `appearance.bg.imageFilter` | Image files | 图片文件 |
| `appearance.bg.imageHint` | PNG / JPG / WebP / BMP. The picture is copied into the app's data folder and covered to fit the window. | 支持 PNG / JPG / WebP / BMP，图片会复制到软件数据目录并按窗口比例铺满。 |
| `appearance.bg.imageMissing` | Chosen image is missing | 找不到所选图片 |
| `appearance.bg.noImage` | No image chosen | 尚未选择图片 |
| `appearance.bg.pause` | Pause | 暂停 |
| `appearance.bg.pickImage` | Choose image… | 选择图片… |
| `appearance.bg.play` | Play | 继续播放 |
| `appearance.bg.primary` | Primary colour | 主色 |
| `appearance.bg.secondary` | Secondary colour | 副色 |
| `appearance.bg.solid` | Solid colour | 纯色 |
| `appearance.bg.speed` | Speed | 速度 |
| `appearance.bg.style.aurora` | Aurora | 极光 |
| `appearance.bg.style.flow` | Flowing light | 流光 |
| `appearance.bg.style.stars` | Star dust | 星尘 |
| `appearance.bg.third` | Third colour | 第三色 |
| `appearance.bg.useThird` | Use a third colour | 启用第三色 |
| `appearance.colors.hint` | Each swatch or hex box controls one interface element. Changes apply live and are saved automatically. | 每个色块或十六进制输入框对应一个界面元素；改动实时生效并自动保存。 |
| `appearance.colors.invalid` | Enter a colour like #5a58d6 (3 or 6 hex digits). | 请输入类似 #5a58d6 的颜色值（3 或 6 位十六进制）。 |
| `appearance.colors.reset` | Reset | 恢复 |
| `appearance.glass.enable` | Enable frosted-glass panels | 开启磨砂玻璃面板 |
| `appearance.glass.hint` | Panels mix their colour with the background, so they look like frosted glass floating over it. Strength controls how much background shows through. | 面板颜色会与背景混合，呈现浮在背景上的磨砂玻璃质感；强度越高，背景透出的感觉越明显。 |
| `appearance.glass.strength` | Frosted strength | 磨砂强度 |
| `appearance.group.accent` | Accent colours | 强调色 |
| `appearance.group.canvas` | Canvas & cards | 画布与卡片 |
| `appearance.group.highlight` | Highlight & selection | 高亮与选中 |
| `appearance.group.sidebar` | Sidebar | 侧边栏 |
| `appearance.group.status` | Status colours | 状态色 |
| `appearance.group.text` | Text | 文字 |
| `appearance.preset.cyber` | Cyber Neon | 赛博霓虹 |
| `appearance.preset.default` | Default · Lavender | 默认 · 薰衣草 |
| `appearance.preset.forest` | Forest Mist | 森林雾 |
| `appearance.preset.minimal` | Minimal White | 极简白 |
| `appearance.preset.starry` | Starry Night | 星夜紫 |
| `appearance.preset.warm` | Warm Lamplight | 暖光夜话 |
| `appearance.presetHint` | Click a preset to apply it instantly. Any colour you change afterwards is kept as a custom theme. | 点击预设立即生效；之后手动改的任意颜色都会保存为自定义主题。 |
| `appearance.presets` | Theme presets | 主题预设 |
| `appearance.preview` | Live preview | 实时预览 |
| `appearance.previewHint` | The whole app recolours immediately — pages, sidebar, cards, buttons, inputs, editor and status bar. | 整个软件立即换色——页面、侧栏、卡片、按钮、输入框、编辑器和状态栏都会跟着变。 |
| `appearance.resetDefault` | Reset everything to default | 恢复全部默认 |
| `appearance.section.background` | Background | 背景 |
| `appearance.section.colors` | Colours — every element | 颜色 — 每个元素都能单独选 |
| `appearance.section.glass` | Frosted glass | 磨砂玻璃 |
| `appearance.statusCustom` | Custom theme · based on {preset} | 自定义主题 · 基于「{preset}」 |
| `appearance.statusPreset` | Preset · {preset} | 当前预设 · {preset} |
| `appearance.token.accent` | Accent | 强调色 |
| `appearance.token.accent_2` | Secondary accent | 辅助强调色 |
| `appearance.token.accent_2_soft` | Secondary accent soft | 辅助强调色·浅底 |
| `appearance.token.accent_disabled` | Accent disabled | 强调色·禁用 |
| `appearance.token.accent_hover` | Accent hover | 强调色·悬停 |
| `appearance.token.accent_ink` | Accent text | 强调色·文字 |
| `appearance.token.accent_pressed` | Accent pressed | 强调色·按下 |
| `appearance.token.accent_soft` | Accent soft background | 强调色·浅底 |
| `appearance.token.background` | Page background | 页面背景 |
| `appearance.token.card_shadow` | Card shadow | 卡片阴影 |
| `appearance.token.danger` | Danger | 危险色 |
| `appearance.token.danger_hover` | Danger hover | 危险色·悬停 |
| `appearance.token.danger_line` | Danger border | 危险按钮边线 |
| `appearance.token.danger_line_active` | Danger border active | 危险按钮边线·悬停 |
| `appearance.token.danger_soft` | Danger soft | 危险色·浅底 |
| `appearance.token.gold` | Gold highlight | 金色点缀 |
| `appearance.token.gold_soft` | Gold soft | 金色浅底 |
| `appearance.token.ink` | Body text | 正文文字 |
| `appearance.token.line` | Divider | 分隔线 |
| `appearance.token.line_strong` | Strong border | 强调边线 |
| `appearance.token.muted` | Muted text | 次要文字 |
| `appearance.token.on_accent` | Text on accent | 主按钮文字 |
| `appearance.token.on_accent_disabled` | Disabled text on accent | 主按钮禁用文字 |
| `appearance.token.selection` | Selection background | 选中底色 |
| `appearance.token.selection_ink` | Selection text | 选中文字 |
| `appearance.token.sidebar` | Sidebar background | 侧栏背景 |
| `appearance.token.sidebar_active` | Sidebar selected | 侧栏选中 |
| `appearance.token.sidebar_active_text` | Sidebar selected text | 侧栏选中文字 |
| `appearance.token.sidebar_hover` | Sidebar hover | 侧栏悬停 |
| `appearance.token.sidebar_line` | Sidebar divider | 侧栏分隔线 |
| `appearance.token.sidebar_muted` | Sidebar muted text | 侧栏次要文字 |
| `appearance.token.sidebar_online` | Online dot | 在线指示点 |
| `appearance.token.sidebar_text` | Sidebar text | 侧栏文字 |
| `appearance.token.sidebar_title` | Sidebar title | 侧栏标题 |
| `appearance.token.subtle` | Subtle text | 弱化文字 |
| `appearance.token.success` | Success | 成功色 |
| `appearance.token.success_soft` | Success soft | 成功色·浅底 |
| `appearance.token.surface` | Card surface | 卡片表面 |
| `appearance.token.surface_alt` | Secondary surface | 次级表面 |
| `appearance.token.surface_soft` | Soft surface | 柔和表面 |
| `appearance.token.warning` | Warning | 警告色 |
| `appearance.token.warning_soft` | Warning soft | 警告色·浅底 |

## 令牌分组（TOKEN_GROUPS）

- **canvas**（`appearance.group.canvas`）：`background`、`surface`、`surface_alt`、`surface_soft`、`card_shadow`、`line`、`line_strong`
- **sidebar**（`appearance.group.sidebar`）：`sidebar`、`sidebar_hover`、`sidebar_active`、`sidebar_active_text`、`sidebar_title`、`sidebar_text`、`sidebar_muted`、`sidebar_line`、`sidebar_online`
- **text**（`appearance.group.text`）：`ink`、`muted`、`subtle`、`on_accent`、`on_accent_disabled`
- **accent**（`appearance.group.accent`）：`accent`、`accent_hover`、`accent_pressed`、`accent_soft`、`accent_ink`、`accent_disabled`、`accent_2`、`accent_2_soft`
- **highlight**（`appearance.group.highlight`）：`gold`、`gold_soft`、`selection`、`selection_ink`
- **status**（`appearance.group.status`）：`danger`、`danger_hover`、`danger_soft`、`danger_line`、`danger_line_active`、`success`、`success_soft`、`warning`、`warning_soft`

## 预设（PRESETS）

- `default` → `appearance.preset.default`
- `warm` → `appearance.preset.warm`
- `minimal` → `appearance.preset.minimal`
- `forest` → `appearance.preset.forest`
- `starry` → `appearance.preset.starry`
- `cyber` → `appearance.preset.cyber`

