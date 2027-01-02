# StoryLoom v3.0 · 老福特（LOFTER）页面 i18n 键清单

> 页面文件：`src/storyloom/native/lofter.py`。页面文案全部通过 `self.t()` 读取（键名以 `lofter.` 开头）；
> 缺键时 `translate()` 会返回键本身，因此集成前请把下面的条目加入 `src/storyloom/native/i18n.py` 的 `TEXT` 字典。
> 额外需要 `nav.lofter`（侧边栏导航标题，以及 `NAV_ITEMS` / `NAV_GROUPS` 中的 `lofter` 项）。
> 共 102 个键：`nav.lofter` + 101 个 `lofter.*`。

## 需要加入 `TEXT` 的条目

```python
    "nav.lofter": ("LOFTER", "老福特"),
    "lofter.subtitle": ("Sign in with your own LOFTER account, import drafts, and pre-fill or publish posts in the browser.", "用你自己的老福特账号登录、导入草稿箱，并在浏览器里预填或发布文章。"),
    "lofter.accountSection": ("LOFTER account", "老福特账号"),
    "lofter.chipLoggedIn": ("Signed in", "已登录"),
    "lofter.chipLoggedOut": ("Not signed in", "未登录"),
    "lofter.chipUnavailable": ("Unavailable", "不可用"),
    "lofter.notLoggedIn": ("Not signed in to LOFTER", "尚未登录老福特"),
    "lofter.accountUnknown": ("LOFTER account", "老福特账号"),
    "lofter.accountUnknownDetail": ("Signed in (account details unavailable)", "已登录（未获取到账号资料）"),
    "lofter.accountBlog": ("Blog: {value}", "博客：{value}"),
    "lofter.accountNick": ("Nickname: {value}", "昵称：{value}"),
    "lofter.accountId": ("Blog ID: {value}", "博客 ID：{value}"),
    "lofter.browserOpen": ("Browser window is open", "浏览器窗口已打开"),
    "lofter.unavailableTitle": ("LOFTER automation unavailable", "老福特功能暂不可用"),
    "lofter.unavailable": ("Playwright or a supported browser is missing. Install Microsoft Edge / Google Chrome and run pip install playwright.", "缺少 Playwright 或可用浏览器。请安装 Microsoft Edge / Google Chrome，并执行 pip install playwright。"),
    "lofter.serviceMissing": ("The LOFTER service is not connected to the runtime (LofterService is missing).", "运行时没有接入老福特服务（LofterService 未创建）。"),
    "lofter.loginButton": ("Sign in to LOFTER (opens browser)", "登录老福特（打开浏览器）"),
    "lofter.checkButton": ("Check sign-in", "检测登录状态"),
    "lofter.logoutButton": ("Sign out", "退出登录"),
    "lofter.loginNotice": ("Sign-in happens on the official LOFTER page in the opened browser (password, SMS code, QR code or third-party sign-in). StoryLoom never sees or stores your password; the session lives only in the dedicated browser profile.", "登录在打开的老福特官方页面完成（密码、验证码、扫码或第三方授权均可），软件不接触也不保存密码；会话仅保存在专用的浏览器配置目录中。"),
    "lofter.loginWaiting": ("Browser opened. Finish signing in on the LOFTER page; waiting for the login to complete…", "已打开浏览器，请在弹出的老福特页面完成登录，正在等待登录成功…"),
    "lofter.loginSuccess": ("Signed in to LOFTER: {account}", "已登录老福特：{account}"),
    "lofter.loginSuccessNoName": ("Signed in to LOFTER.", "已登录老福特。"),
    "lofter.loginFailed": ("Sign-in was not completed: {error}", "登录未完成：{error}"),
    "lofter.loginTitle": ("LOFTER sign-in", "老福特登录"),
    "lofter.checkRunning": ("Checking the LOFTER session…", "正在检测老福特登录状态…"),
    "lofter.checkDone": ("Session check finished.", "登录状态检测完成。"),
    "lofter.checkFailed": ("Session check failed: {error}", "登录状态检测失败：{error}"),
    "lofter.logoutConfirmTitle": ("Sign out of LOFTER", "退出老福特登录"),
    "lofter.logoutConfirm": ("Sign out of LOFTER and delete the dedicated browser profile (cookies are removed)?", "确定退出老福特登录并清除专用浏览器配置（含会话 Cookie）吗？"),
    "lofter.logoutRunning": ("Signing out and clearing the browser profile…", "正在退出登录并清理浏览器配置…"),
    "lofter.logoutDone": ("Signed out of LOFTER; the local session was cleared.", "已退出老福特登录，本地会话已清除。"),
    "lofter.logoutFailed": ("Sign-out failed: {error}", "退出登录失败：{error}"),
    "lofter.waitingForLogin": ("Browser is open; finish signing in on the LOFTER page.", "浏览器已打开，请先在老福特页面完成登录。"),
    "lofter.loginFirst": ("Sign in to LOFTER first, then refresh the draft box.", "请先登录老福特，再刷新草稿箱。"),
    "lofter.draftsSection": ("Draft box", "草稿箱"),
    "lofter.draftsCount": ("{count} drafts", "{count} 篇草稿"),
    "lofter.draftsNotice": ("Open the draft box in your signed-in browser session, collect draft titles from the page and network responses, then import selected drafts into the article library. The same draft updates the same article and is skipped when unchanged.", "用已登录的浏览器会话打开草稿箱，从页面与网络响应中提取草稿列表；勾选后导入文章库。同一草稿再次导入会更新同一篇文章，内容未变则跳过。"),
    "lofter.refreshDrafts": ("Refresh drafts", "刷新草稿箱"),
    "lofter.selectAll": ("Select all", "全选"),
    "lofter.importSelected": ("Import selected", "导入选中"),
    "lofter.draftsLoading": ("Opening the LOFTER draft box and reading drafts…", "正在打开老福特草稿箱并读取草稿…"),
    "lofter.draftsLoaded": ("Found {count} drafts.", "共找到 {count} 篇草稿。"),
    "lofter.draftsFailed": ("Could not read the draft box: {error}", "读取草稿箱失败：{error}"),
    "lofter.draftsEmpty": ("No drafts yet. Sign in and click “Refresh drafts”.", "还没有草稿。登录后点击「刷新草稿箱」。"),
    "lofter.updatedShort": ("Updated {time}", "更新于 {time}"),
    "lofter.wordsShort": ("{count} words", "{count} 字"),
    "lofter.untitledDraft": ("(untitled draft)", "（无标题草稿）"),
    "lofter.untitledArticle": ("(untitled article)", "（无标题文章）"),
    "lofter.untitledChapter": ("(untitled chapter)", "（无标题章节）"),
    "lofter.untitledPost": ("(untitled)", "（无标题）"),
    "lofter.importStarting": ("Importing {count} drafts…", "正在导入 {count} 篇草稿…"),
    "lofter.importProgress": ("Importing {current}/{total}: {title}", "正在导入 {current}/{total}：{title}"),
    "lofter.importResultLabel": ("Import results", "导入结果"),
    "lofter.importEmpty": ("No import results.", "没有导入结果。"),
    "lofter.importNothingSelected": ("Select at least one draft first.", "请先勾选至少一篇草稿。"),
    "lofter.importFailed": ("Import failed: {error}", "导入失败：{error}"),
    "lofter.importSummary": ("Finished {total}: imported {imported}, updated {updated}, skipped {skipped}, failed {failed}.", "处理完成 {total} 篇：导入 {imported}，更新 {updated}，跳过 {skipped}，失败 {failed}。"),
    "lofter.importStatus.imported": ("Imported", "已导入"),
    "lofter.importStatus.updated": ("Updated", "已更新"),
    "lofter.importStatus.skipped": ("Skipped (unchanged)", "已跳过（内容未变）"),
    "lofter.importStatus.failed": ("Failed", "失败"),
    "lofter.articleRef": ("article #{id}", "文章 #{id}"),
    "lofter.kind.text": ("Text", "文字"),
    "lofter.kind.long": ("Long article", "长文章"),
    "lofter.kind.image": ("Image", "图片"),
    "lofter.kind.video": ("Video", "视频"),
    "lofter.kind.draft": ("Draft", "草稿"),
    "lofter.publishSection": ("Publish to LOFTER", "发布到老福特"),
    "lofter.publishNotice": ("Fills LOFTER's own text composer (title, body, tags) in a real browser. The default mode only pre-fills; nothing is posted until you click Publish in the browser.", "在真实浏览器里使用老福特官方「文字」发文弹窗，自动填好标题、正文和标签。默认模式只预填，最终仍由你在浏览器里点击发布。"),
    "lofter.articleLabel": ("Article", "文章"),
    "lofter.chapterLabel": ("Chapter", "章节"),
    "lofter.wholeArticle": ("(whole article)", "（整篇文章）"),
    "lofter.titleLabel": ("Title", "标题"),
    "lofter.tagsLabel": ("Tags", "标签"),
    "lofter.modeLabel": ("Mode", "模式"),
    "lofter.tagsHint": ("Separate tags with commas (Chinese commas also work); up to 10 tags, each at most 20 characters. Tags are optional.", "标签用逗号分隔（中文逗号、顿号亦可），最多 10 个，每个不超过 20 个字符；可留空。"),
    "lofter.publishLimits": ("Limits: only the “Text” composer (#publish=text) is supported. Long-form articles and long-series chapters are not automated. Images are never uploaded to the LOFTER image host — they appear as [图片] placeholders and must be inserted manually; auto/draft modes are blocked when the article contains images unless placeholders are explicitly allowed. 50-character title limit.", "限制：仅支持老福特「文字」发文弹窗（#publish=text）；「长文章」与长篇连载章节未实现自动发布。图片不会自动上传到老福特图床，正文中以「[图片]」占位，需在浏览器里手动替换；含图片时「自动发布/存为草稿」会被阻止（除非显式允许占位符）。标题上限 50 字。"),
    "lofter.modeAssist": ("Pre-fill only (recommended) — I confirm and publish in the browser", "仅预填（推荐）——由我在浏览器中确认并发布"),
    "lofter.modeDraft": ("Save as draft", "存为草稿"),
    "lofter.modeAuto": ("Auto-publish (clicks Publish and verifies the result)", "自动发布（自动点击发布并校验结果）"),
    "lofter.publishButton": ("Publish to LOFTER", "发布到老福特"),
    "lofter.publishLogLabel": ("Publish result", "发布结果"),
    "lofter.publishRunning": ("Working on the LOFTER composer; please wait…", "正在操作老福特发文弹窗，请稍候…"),
    "lofter.publishDone": ("LOFTER publish action finished.", "老福特发布操作已完成。"),
    "lofter.publishFailedPlain": ("Publish failed.", "发布失败。"),
    "lofter.publishSuccess": ("Success: {message}", "成功：{message}"),
    "lofter.publishFailedLine": ("Failed: {message}", "失败：{message}"),
    "lofter.publishUrl": ("URL: {url}", "地址：{url}"),
    "lofter.publishWarnings": ("Notes:", "注意事项："),
    "lofter.publishConfirmTitle": ("Publish to LOFTER", "发布到老福特"),
    "lofter.publishConfirm": ("Publish “{title}” to LOFTER in mode “{mode}”?", "确定以「{mode}」模式把《{title}》发布到老福特吗？"),
    "lofter.publishConfirmAuto": ("Auto-publish will click LOFTER's Publish button for you. Please check the title, body and tags in the browser first — you are responsible for the final content.", "自动发布模式下，软件会替你点击老福特的发布按钮。请先在浏览器里核对标题、正文和标签，最终内容由你负责。"),
    "lofter.noArticle": ("No article is selected. Refresh the article list and try again.", "尚未选择文章，请刷新文章列表后重试。"),
    "lofter.diagnosticsHint": ("Diagnostics: {path}", "诊断信息：{path}"),
    "lofter.diagnosticsPath": ("Diagnostics folder: {path}", "诊断目录：{path}"),
    "lofter.profilePath": ("Browser profile (sensitive, excluded from backups): {path}", "浏览器配置目录（敏感数据，不纳入备份）：{path}"),
    "lofter.openDiagDir": ("Open diagnostics folder", "打开诊断目录"),
    "lofter.openProfileDir": ("Open browser profile folder", "打开浏览器配置目录"),
    "lofter.openDirFailed": ("Could not open the folder: {path}", "无法打开目录：{path}"),
    "lofter.aboutSection": ("How it works & diagnostics", "说明与诊断"),
    "lofter.aboutNotice": ("LOFTER has no public API. This feature drives your own local browser (Edge / Chrome) through Playwright — it does not store your password or bypass verification. The login page and draft box can change at any time, so some steps are heuristic; if a step fails, open the diagnostics folder and send latest.json (redacted; no cookies or tokens). The browser profile lives in the data directory and is sensitive.", "老福特没有公开 API。本功能通过 Playwright 驱动本机浏览器（Edge / Chrome），不保存账号密码，也不绕过验证码。老福特页面随时可能改版，部分步骤依赖启发式识别；如果失败，请把诊断目录里的 latest.json（已脱敏，不含 Cookie/Token）反馈给开发者。浏览器配置目录包含登录态，属于敏感数据。"),
```

## 占位符说明

- `{value}`：账号资料值（`lofter.accountBlog/Nick/Id`）。
- `{count}`：草稿数量 / 字数。
- `{time}`：格式化后的更新时间。
- `{account}`：登录成功后的昵称或博客名。
- `{error}`：失败原因（来自服务层的中文错误信息或异常字符串）。
- `{title}` / `{mode}`：发布确认对话框中的标题与模式名。
- `{current}` / `{total}` / `{imported}` / `{updated}` / `{skipped}` / `{failed}`：导入进度与汇总。
- `{id}`：StoryLoom 文章编号。
- `{path}`：诊断目录 / 浏览器配置目录路径。
- `{url}`：发布后的页面地址。
- `{message}`：发布结果消息（来自服务层）。

## 集成提示

- 页面类：`storyloom.native.lofter.LofterPage`。
- 接入：`NativeApplication.PAGE_CLASSES["lofter"] = LofterPage`；`NAV_ITEMS` 增加
  `("lofter", "◈", "nav.lofter")`（图标可自选）；`NAV_GROUPS` 的 `nav.group.workspace` 或 `studio` 中加入 `"lofter"`。
- 依赖：`runtime.lofter`（`LofterService`）、`runtime.articles`（`ArticleService`）、`runtime.articles_tree()`、
  `runtime.data_dir`、`app.t()`、`app.set_status()`、`app.show_error()`、`app.pages`、`app.after_agent_tool()`。
- 服务层抛出的错误/警告/发布结果消息目前为中文（`LofterService` 内部生成），页面直接展示；i18n 仅覆盖页面自有文案。
- `lofter.publishLimits` 明确说明只支持「文字」弹窗；长文章/合集章节会抛出带说明的 `ValueError`。

