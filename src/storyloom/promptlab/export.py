"""Batch prompt exports."""

import csv
import io
import json
from typing import Any


def export_items(
    items: list[dict[str, Any]], fmt: str, english_only: bool = False
) -> tuple[str, str]:
    if english_only:
        keys = [
            "scene_index",
            "source_quote",
            "positive_en",
            "negative_en",
            "style_en",
            "final_positive",
            "notes",
        ]
        items = [{key: item.get(key, "") for key in keys} for item in items]
    if fmt == "json":
        return json.dumps(items, ensure_ascii=False, indent=2), "application/json"
    if fmt == "csv":
        output = io.StringIO(newline="")
        fields = list(items[0]) if items else ["scene_index", "positive_en", "negative_en"]
        writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(items)
        return output.getvalue(), "text/csv"
    if fmt == "txt":
        blocks = []
        for item in items:
            lines = [f"Scene {item.get('scene_index', '')}"]
            lines.append(f"Positive: {item.get('final_positive') or item.get('positive_en', '')}")
            lines.append(f"Negative: {item.get('negative_en', '')}")
            lines.append(f"Style: {item.get('style_en', '')}")
            if not english_only:
                lines.append(f"中文对照: {item.get('positive_zh', '')}")
            blocks.append("\n".join(lines))
        return "\n\n".join(blocks) + "\n", "text/plain"
    raise ValueError("Export format must be json, csv, or txt.")
