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
    scenes = []
    for index in range(count):
        scenes.append(
            {
                "scene_index": index + 1,
                "source_quote": "A quiet station waits beneath the evening rain.",
                "positive_en": "a lone traveler on a rain-slick station platform, distant train lights, reflective puddles, atmospheric depth",
                "negative_en": "text, watermark, blurry, extra limbs",
                "style_en": "cinematic realism, soft ambient light, muted colors",
                "positive_zh": "雨后站台上的一位旅人，远处列车灯光，积水倒影，空气透视",
                "negative_zh": "文字，水印，模糊，多余肢体",
                "style_zh": "写实电影感，柔和环境光，低饱和色彩",
                "notes": "Generic offline demo scene.",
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
                "appearance": "",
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
                "appearance": "",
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
