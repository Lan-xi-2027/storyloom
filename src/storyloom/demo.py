"""Generic fictional content for the offline demo."""

from storyloom.db import Database, utcnow

SAMPLE_TITLE = "The Last Train to Bellweather"
SAMPLE_CONTENT = """# The Last Train to Bellweather

Rain silvered the empty platform. Mara checked the station clock, then the unsigned letter in her coat pocket. Beyond the glass roof, the town's old observatory caught the final light of day.

A porter wheeled a cart past the locked ticket office. He told her the last train had been cancelled, but a moment later she heard a whistle beyond the hills.

At the far end of the platform, a single lamp flickered above a door she had never noticed before.
"""


def seed_demo(database: Database) -> None:
    if database.fetch_one("SELECT id FROM articles LIMIT 1"):
        return
    now = utcnow()
    article_id = database.execute(
        "INSERT INTO articles(title, content, format, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
        (SAMPLE_TITLE, SAMPLE_CONTENT, "markdown", now, now),
    )
    database.execute(
        "INSERT INTO chapters(article_id, title, content, position, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (article_id, "The Empty Platform", SAMPLE_CONTENT, 0, now, now),
    )


def demo_scenes(prompt: str) -> dict:
    count = 2
    import re

    match = re.search(r"(?:Generate|生成)\s+(\d+)", prompt)
    if match:
        count = max(1, min(12, int(match.group(1))))
    positive_en = (
        "A cinematic, highly detailed illustration of a lone traveler standing on a "
        "rain-slicked station platform at dusk. A young adult woman in her mid twenties, "
        "tall and slender, with damp shoulder-length dark brown hair tucked behind one ear "
        "and tired grey-green eyes, stands in the midground facing slightly away from the "
        "camera. She wears a charcoal wool overcoat with a raised collar over a cream "
        "cable-knit sweater and dark trousers, one hand gripping the handle of a small worn "
        "canvas suitcase, a folded unsigned letter peeking from her coat pocket. Her "
        "shoulders are slightly hunched against the drizzle and her expression is quiet, "
        "wary and quietly hopeful. The platform is worn black stone covered in thin "
        "reflective water, glistening under rows of amber sodium lamps; a wooden bench, a "
        "rusted timetable board without readable text and the edge of a corrugated canopy "
        "frame the composition. Far down the tracks the headlight of an approaching train "
        "blooms into a soft volumetric beam, picking out drifting rain and long reflections "
        "across the wet ground. Eye-level 35mm shot, rule-of-thirds framing, foreground "
        "raindrop bokeh, sharp midground subject and softly blurred background. Overcast "
        "twilight, cool blue-grey palette warmed by amber lantern light, delicate rim light "
        "along her hair and shoulders, subtle film grain, natural filmic colour grading, "
        "realistic textures in wet stone, wool and leather, cinematic realism with a "
        "professional concept-art finish and crisp, clean rendering."
    )
    negative_en = (
        "blurry, lowres, jpeg artifacts, watermark, signature, logo, readable text, caption, "
        "speech bubble, extra fingers, fused fingers, deformed hands, extra limbs, missing "
        "limbs, distorted face, asymmetrical eyes, bad proportions, out-of-frame crop, "
        "duplicated character, floating objects, broken perspective, cluttered composition, "
        "plastic skin, oversaturated colors, harsh flash, flat lighting, cheap 3d render, "
        "poorly drawn, ugly"
    )
    style_en = (
        "Cinematic realism rendered like a 35mm film still: physically based lighting with "
        "soft falloff, natural skin and fabric micro-texture, subtle film grain, gentle "
        "anamorphic lens flare, shallow depth of field, restrained teal-and-amber colour "
        "grading with deep shadows and warm practical lights, motivated key light and "
        "atmospheric haze, sharp subject focus, high dynamic range and a polished "
        "professional concept-art finish."
    )
    positive_zh = (
        "写实电影感的精致插画：黄昏时分，一位孤独的旅人站在被雨水打湿的站台上。画面中景是"
        "一位二十多岁的年轻女性，身材高挑纤细，深棕色及肩长发被雨打湿、别到一侧耳后，灰绿色"
        "的眼睛里带着疲惫却安静的神情，身体略微侧向镜头。她身穿立起领口的炭灰色羊毛大衣，"
        "内搭奶油色麻花针织毛衣和深色长裤，一只手握着一只磨旧的帆布行李箱把手，大衣口袋里"
        "露出一封折起、没有署名的信。她的肩膀微微缩起抵着细雨，神情安静、警惕又隐约带着期盼。"
        "站台是湿漉漉的旧黑色石板，薄薄积水映出琥珀色的钠灯；木长椅、生锈的时刻表（上面的"
        "文字不可辨认）和波浪铁皮雨棚的边缘构成画面框架。远处轨道尽头，一列驶来列车的车头灯"
        "化作柔和的体积光束，照亮飘落的雨丝，并在积水中拉出长长的倒影。与视线平齐的 35mm "
        "镜头，三分法构图，前景是虚化的雨滴，中景人物清晰，背景柔和虚化。阴云密布的暮色，"
        "冷蓝灰色调被琥珀色灯光点亮，发丝和肩线带着细腻的轮廓光，轻微胶片颗粒，自然的电影"
        "调色，湿石、羊毛和皮革的质感写实，整体是写实电影感与专业概念艺术的完成度，线条干净、"
        "渲染清晰。"
    )
    negative_zh = (
        "模糊，低分辨率，压缩噪点，水印，签名，标志，可读文字，字幕，对话气泡，多余的手指，"
        "手指粘连，手部畸形，多余肢体，缺失肢体，面部扭曲，双眼不对称，比例失调，画面裁切"
        "出框，角色重复，悬浮物体，透视错误，构图杂乱，塑料皮肤，色彩过饱和，生硬闪光，平光"
        "照明，廉价三维渲染，画工拙劣，丑陋"
    )
    style_zh = (
        "写实电影感，呈现 35mm 胶片剧照质感：基于物理的光照与柔和衰减，自然的皮肤与织物微"
        "纹理，细微胶片颗粒，轻柔的变形宽银幕镜头光晕，浅景深，克制的青橙色调与深重阴影，"
        "暖色实用光源，有动机的主光与空气雾感，主体对焦锐利，高动态范围，专业概念艺术级的"
        "完成度，画面层次分明、细节丰富、整体质感统一，适合作为专业插画与概念设计参考。"
    )
    scenes = []
    for index in range(count):
        scenes.append(
            {
                "scene_index": index + 1,
                "source_quote": "A quiet station waits beneath the evening rain.",
                "positive_en": positive_en,
                "negative_en": negative_en,
                "style_en": style_en,
                "positive_zh": positive_zh,
                "negative_zh": negative_zh,
                "style_zh": style_zh,
                "notes": "Offline demo scene: full-length professional prompt sample.",
            }
        )
    return {"scenes": scenes}


def demo_characters() -> dict:
    return {
        "characters": [
            {
                "name": "Mara",
                "aliases": "",
                "role": "Traveler waiting for the last train",
                "age": "",
                "gender": "",
                "summary": "A young traveler on the empty Bellweather platform, carrying an unsigned letter.",
                "appearance": (
                    "In her mid-twenties, tall and slender; dark-brown shoulder-length hair "
                    "tucked behind one ear, grey-green eyes, a calm, tired expression and a "
                    "quiet, watchful gaze."
                ),
                "outfit": (
                    "Charcoal-grey wool coat with a turned-up collar, cream cable-knit sweater, "
                    "dark trousers, and a worn canvas suitcase."
                ),
                "personality": "Quiet, observant, and hesitant about leaving.",
                "background": "She holds an unsigned letter and waits for a train that was reported cancelled.",
                "relationships": "",
                "voice": "",
                "catchphrases": "",
                "notes": "Generic offline demo character.",
            },
            {
                "name": "The Porter",
                "aliases": "porter",
                "role": "Station porter",
                "age": "",
                "gender": "",
                "summary": "A porter who wheels a cart past the locked ticket office and warns Mara about the train.",
                "appearance": (
                    "An older man of medium height with a weathered, lined face, short greying "
                    "hair, a grey moustache and a brisk, slightly stooped walk."
                ),
                "outfit": (
                    "Dark-blue station uniform jacket with brass buttons, matching trousers, "
                    "a peaked cap and a small lantern."
                ),
                "personality": "",
                "background": "",
                "relationships": "",
                "voice": "",
                "catchphrases": "",
                "notes": "Generic offline demo character.",
            },
        ]
    }


def demo_relations(prompt: str) -> dict:
    """Deterministic relationship edges for the demo roster (ids parsed from the prompt)."""
    import re

    entries = re.findall(r"id=(\d+)[^\n]*?name=([^\n|]+)", prompt)
    names = {name.strip(): int(character_id) for character_id, name in entries}
    if "Mara" in names and "The Porter" in names:
        return {
            "relations": [
                {
                    "source_id": names["Mara"],
                    "target_id": names["The Porter"],
                    "label": "asked about the last train",
                    "detail": "Mara asks The Porter about the cancelled last train.",
                }
            ]
        }
    ids = [int(character_id) for character_id, _ in entries]
    if len(ids) >= 2:
        return {
            "relations": [
                {
                    "source_id": ids[0],
                    "target_id": ids[1],
                    "label": "acquaintance",
                    "detail": "They appear together in the story.",
                }
            ]
        }
    return {"relations": []}
