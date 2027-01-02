# StoryLoom v3.0 · 手机同步页面 i18n 键清单

> 页面文件：`src/storyloom/native/mobile.py`。页面文案全部通过 `self.t("mobile.xxx")` 读取；
> 缺键时 `translate()` 会返回键本身，因此集成前请把下面的条目加入 `src/storyloom/native/i18n.py` 的 `TEXT` 字典。
> 额外需要 `nav.mobile`（侧边栏导航标题，以及 `NAV_ITEMS` / `NAV_GROUPS` 中的 `mobile` 项）。
> 共 34 个键：`nav.mobile` + 33 个 `mobile.*`。

## 需要加入 `TEXT` 的条目

```python
    "nav.mobile": ("Mobile sync", "手机同步"),
    "mobile.subtitle": (
        "Access this computer's StoryLoom from a phone on the same Wi-Fi",
        "在同一个 Wi-Fi 下用手机浏览器访问电脑端的 StoryLoom",
    ),
    "mobile.statusTitle": ("Mobile sync", "手机同步"),
    "mobile.statusHint": (
        "Only starts after you click Start. The phone shares this computer's data and AI "
        "settings in real time. No image generation on the phone.",
        "只有点击开启后才会启动局域网服务。手机与电脑共用同一份作品库和 AI 配置，实时同步；"
        "手机端不提供生图功能。",
    ),
    "mobile.running": ("Running", "运行中"),
    "mobile.stopped": ("Stopped", "未开启"),
    "mobile.start": ("Start mobile sync", "开启手机同步"),
    "mobile.stop": ("Stop", "停止同步"),
    "mobile.refresh": ("Refresh", "刷新状态"),
    "mobile.starting": ("Starting or stopping the mobile server...", "正在启动或停止手机同步..."),
    "mobile.startFailed": ("Mobile sync could not be started", "手机同步启动失败"),
    "mobile.addressesTitle": ("Phone addresses", "手机访问地址"),
    "mobile.addressesHint": (
        "Turn on mobile sync to see the addresses for your phone.",
        "开启后这里会显示手机访问地址",
    ),
    "mobile.copy": ("Copy", "复制"),
    "mobile.copied": ("Copied to clipboard.", "已复制到剪贴板。"),
    "mobile.noLan": (
        "No LAN address found. Check that this computer is connected to Wi-Fi or a phone hotspot.",
        "没有检测到局域网地址。请检查电脑是否已连接 Wi-Fi 或手机热点。",
    ),
    "mobile.tokenTitle": ("Pairing token", "配对令牌"),
    "mobile.tokenHint": (
        "The token lives in data/mobile_sync.json (not in the portable backup). Phones send it "
        "with every request; use Regenerate to disconnect paired phones.",
        "令牌保存在数据目录的 mobile_sync.json 中（不会写进便携备份）。手机每次请求都会带上它；"
        "重新生成后，已配对的手机需要重新扫码。",
    ),
    "mobile.show": ("Show", "显示"),
    "mobile.hide": ("Hide", "隐藏"),
    "mobile.regenerate": ("Regenerate token", "重新生成令牌"),
    "mobile.regenerateConfirm": (
        "Regenerating the token disconnects every paired phone. The server restarts if it is "
        "running. Continue?",
        "重新生成后，所有已配对的手机都会断开，需要重新扫码。正在运行的同步服务会重启，继续吗？",
    ),
    "mobile.regenerateDone": ("Pairing token regenerated.", "配对令牌已更新。"),
    "mobile.qrHint": (
        "Scan with your phone camera to open StoryLoom.",
        "用手机相机扫码即可打开 StoryLoom 手机版。",
    ),
    "mobile.qrUnavailable": (
        "QR code unavailable (qrcode / Pillow not installed). Copy the address above instead.",
        "二维码组件不可用（未安装 qrcode 或 Pillow），请改为复制上方地址。",
    ),
    "mobile.helpTitle": ("Before your phone can connect", "手机连不上时请检查"),
    "mobile.helpWifi": (
        "Phone and computer must be on the same Wi-Fi / LAN.",
        "手机和电脑必须连接同一个 Wi-Fi / 局域网。",
    ),
    "mobile.helpFirewall": (
        "If Windows Firewall asks, allow access on private networks.",
        "首次开启时 Windows 防火墙可能会询问，请允许专用网络访问。",
    ),
    "mobile.helpAp": (
        "Router AP isolation / guest network blocks phone-to-computer access.",
        "路由器开启了 AP 隔离（或使用访客网络）时，手机无法访问电脑。",
    ),
    "mobile.helpSecurity": (
        "Only enable this on a network you trust; the port closes when you stop sync.",
        "请只在信任的局域网内开启；停止同步后端口立即关闭。",
    ),
    "mobile.helpNoImages": (
        "The phone version has no image generation; prompts, writing, characters and LOFTER "
        "are available.",
        "手机端不提供生图 / 本地生图 / 图片库；提示词工坊只写提示词，AI 助手的生图类工具已禁用。",
    ),
    "mobile.unavailable": (
        "Mobile sync is unavailable in this build.",
        "手机同步不可用：当前版本没有启用局域网服务模块。",
    ),
    "mobile.clients": ("{count} device(s) have connected", "已连接设备 {count} 台"),
    "mobile.lastSeen": ("last seen {time}", "最近访问 {time}"),
```

## 使用到的键（按页面出现顺序）

`nav.mobile`、`mobile.subtitle`、`mobile.statusTitle`、`mobile.statusHint`、`mobile.running`、`mobile.stopped`、
`mobile.start`、`mobile.stop`、`mobile.refresh`、`mobile.starting`、`mobile.startFailed`、
`mobile.addressesTitle`、`mobile.addressesHint`、`mobile.copy`、`mobile.copied`、`mobile.noLan`、
`mobile.tokenTitle`、`mobile.tokenHint`、`mobile.show`、`mobile.hide`、`mobile.regenerate`、
`mobile.regenerateConfirm`、`mobile.regenerateDone`、`mobile.qrHint`、`mobile.qrUnavailable`、
`mobile.helpTitle`、`mobile.helpWifi`、`mobile.helpFirewall`、`mobile.helpAp`、`mobile.helpSecurity`、
`mobile.helpNoImages`、`mobile.unavailable`、`mobile.clients`、`mobile.lastSeen`。

## 需要同时改的导航与页面映射（由 lead 接线）

```python
# src/storyloom/native/app.py
from .mobile import MobileSyncPage

PAGE_CLASSES: ClassVar[dict[str, type[Page]]] = {
    ...
    "mobile": MobileSyncPage,
}
# NAV_ITEMS / NAV_GROUPS：把 ("mobile", "▢", "nav.mobile") 放进系统组；
# 系统组的快捷键绑定（如有）也要包含 mobile。
```

`mobile.clients` 用 `str.format(count=...)`，`mobile.lastSeen` 用 `str.format(time=...)`，其余键没有占位符。
