"""Small native-interface catalog, independent from browser language preferences."""

from __future__ import annotations

import locale

TEXT = {
    "app.tagline": ("Local writing workbench", "本地写作工作台"),
    "nav.library": ("Article library", "文章库"),
    "nav.writing": ("AI writing", "AI 写作"),
    "nav.prompts": ("Prompt workshop", "提示词工坊"),
    "nav.styles": ("Style templates", "风格模板"),
    "nav.images": ("Image library", "图片库"),
    "nav.settings": ("Settings", "设置"),
    "common.save": ("Save", "保存"),
    "common.delete": ("Delete", "删除"),
    "common.cancel": ("Cancel", "取消"),
    "common.close": ("Close", "关闭"),
    "common.copy": ("Copy", "复制"),
    "common.refresh": ("Refresh", "刷新"),
    "common.export": ("Export", "导出"),
    "common.import": ("Import", "导入"),
    "common.ready": ("Ready", "就绪"),
    "common.working": ("Working…", "正在处理…"),
    "common.error": ("Something went wrong", "操作失败"),
    "common.confirmDelete": (
        "Delete the selected item? This cannot be undone.",
        "确定删除选中内容吗？此操作无法撤销。",
    ),
    "common.language": ("Interface language", "界面语言"),
    "common.title": ("Title", "标题"),
    "common.content": ("Content", "正文"),
    "common.search": ("Search", "搜索"),
    "common.none": ("None", "无"),
    "common.demo": ("Offline demo", "离线演示"),
    "common.browse": ("Browse…", "浏览…"),
    "library.subtitle": (
        "Write, organize, search, and import your articles.",
        "写作、整理、搜索并导入文章。",
    ),
    "library.new": ("New article", "新建文章"),
    "library.chapter": ("Add chapter", "添加章节"),
    "library.articles": ("Articles", "文章"),
    "library.chapters": ("Chapters", "章节"),
    "library.empty": (
        "Create an article or import a text file to begin.",
        "新建文章或导入文本文件即可开始。",
    ),
    "library.saved": ("Article saved.", "文章已保存。"),
    "library.select": ("Select an article first.", "请先选择文章。"),
    "library.useWriting": ("Send to AI writing", "发送到 AI 写作"),
    "library.usePrompts": ("Send to prompt workshop", "发送到提示词工坊"),
    "writing.subtitle": (
        "Continue or rewrite with streaming output and cancellation.",
        "流式续写或改写，可随时中断。",
    ),
    "writing.source": ("Source text", "原文"),
    "writing.instruction": ("Additional instruction (optional)", "补充要求（可选）"),
    "writing.continue": ("Continue", "续写"),
    "writing.rewrite": ("Rewrite", "改写"),
    "writing.generate": ("Generate", "开始生成"),
    "writing.stop": ("Stop", "中断"),
    "writing.output": ("Generated text", "生成内容"),
    "writing.replace": ("Replace source with output", "用生成内容替换原文"),
    "writing.append": ("Append output to source", "将生成内容追加到原文"),
    "writing.saveArticle": ("Save as new article", "保存为新文章"),
    "writing.empty": ("Enter some source text first.", "请先输入原文。"),
    "writing.cancelled": ("Generation stopped.", "生成已中断。"),
    "writing.done": ("Generation complete.", "生成完成。"),
    "prompts.subtitle": (
        "Turn prose into editable English prompts with Chinese references.",
        "将正文转换为可编辑英文提示词，并保留中文对照。",
    ),
    "prompts.source": ("Story or scene source", "故事或场景原文"),
    "prompts.style": ("Style template", "风格模板"),
    "prompts.count": ("Scene count", "场景数量"),
    "prompts.size": ("Image size", "图片尺寸"),
    "prompts.generate": ("Generate prompts", "生成提示词"),
    "prompts.history": ("History", "历史记录"),
    "prompts.scene": ("Scene", "场景"),
    "prompts.positive": ("Positive prompt (English)", "正面提示词（英文）"),
    "prompts.negative": ("Negative prompt (English)", "负面提示词（英文）"),
    "prompts.styleEn": ("Style (English)", "风格（英文）"),
    "prompts.translation": ("Chinese reference", "中文对照"),
    "prompts.final": ("Final assembled prompt", "最终组合提示词"),
    "prompts.saveItem": ("Save prompt edits", "保存提示词修改"),
    "prompts.generateImage": ("Generate image", "生成图片"),
    "prompts.exportRun": ("Export this run", "导出本组提示词"),
    "prompts.englishOnly": ("English only", "仅导出英文"),
    "prompts.saved": ("Prompt edits saved.", "提示词修改已保存。"),
    "prompts.generated": ("Prompt run generated.", "提示词组已生成。"),
    "prompts.selectRun": ("Select or generate a prompt run.", "请选择或生成一组提示词。"),
    "images.subtitle": (
        "Generate, inspect, retry, and open locally stored images.",
        "生成、查看、重试并打开本地图片。",
    ),
    "images.open": ("Open image", "打开图片"),
    "images.openFolder": ("Open data folder", "打开数据文件夹"),
    "images.retry": ("Retry generation", "重试生成"),
    "images.status": ("Status", "状态"),
    "images.backend": ("Backend", "后端"),
    "images.seed": ("Seed", "随机种子"),
    "images.none": (
        "No images yet. Generate one from the prompt workshop.",
        "还没有图片，请从提示词工坊生成。",
    ),
    "settings.subtitle": (
        "Configure providers, language, local data, and backups.",
        "配置模型服务、语言、本地数据和备份。",
    ),
    "settings.provider": ("LLM provider", "LLM 服务类型"),
    "settings.preset": ("Provider preset", "服务预设"),
    "settings.baseUrl": ("Base URL", "接口地址"),
    "settings.model": ("Model", "模型"),
    "settings.apiKey": (
        "API key (stored only in this session's environment)",
        "API Key（仅保存到本次会话环境变量）",
    ),
    "settings.keyNotice": (
        "Keys are never written to config.toml or backups. Set the environment variable for future sessions.",
        "密钥不会写入配置文件或备份。以后使用请设置对应环境变量。",
    ),
    "settings.imageProvider": ("Image backend", "生图后端"),
    "settings.imageUrl": ("Image backend URL", "生图后端地址"),
    "settings.test": ("Test connections", "测试连接"),
    "settings.save": ("Save configuration", "保存配置"),
    "settings.demo": ("Use offline demo", "使用离线演示"),
    "settings.normal": ("Use my configuration", "使用我的配置"),
    "settings.backup": ("Export full backup", "导出完整备份"),
    "settings.restore": ("Restore backup", "恢复备份"),
    "settings.restoreWarning": (
        "Restore replaces the current library. A restore point is created first. Continue?",
        "恢复将替换当前文章库，但会先创建恢复点。是否继续？",
    ),
    "settings.saved": ("Configuration saved and reloaded.", "配置已保存并重新加载。"),
    "settings.backupDone": ("Backup exported.", "备份已导出。"),
    "settings.restoreDone": (
        "Backup restored. Please review your library.",
        "备份已恢复，请检查文章库。",
    ),
    "settings.unconfigured": (
        "Choose the offline demo, or enter and test your provider before saving.",
        "请选择离线演示，或填写并测试你的模型服务后保存。",
    ),
    "settings.demoNotice": (
        "Demo data is isolated from your normal workspace and uses no API key or external request.",
        "演示数据与正式工作区隔离，无需 API Key，也不会请求外部服务。",
    ),
}


def language_name(configured: str) -> str:
    if configured in {"zh-CN", "en-US"}:
        return configured
    return "zh-CN" if (locale.getlocale()[0] or "").lower().startswith("chinese") else "en-US"


def translate(key: str, language: str) -> str:
    english, chinese = TEXT.get(key, (key, key))
    return chinese if language == "zh-CN" else english
