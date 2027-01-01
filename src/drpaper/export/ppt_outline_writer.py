"""Validate and persist a presentation handoff produced by the host model.

大纲内容由宿主模型生成并经 make_ppt_outline 工具提交；本模块只做
结构校验（缺字段补默认值、要点截断）与 JSON/Markdown 双格式落盘，
不做任何模型调用。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def validate_outline(value: object) -> dict[str, Any]:
    """校验宿主提交的大纲结构，缺字段补默认值；不合法抛 ValueError。

    每页要点上限 5 条；slides 缺失或非对象页直接拒绝——宁可报错重试，
    不静默修补出残缺交接物。
    """
    if not isinstance(value, dict) or not isinstance(value.get("slides"), list):
        raise ValueError("PPT 大纲 JSON 缺少 slides 数组")
    slides = []
    for number, raw_slide in enumerate(value["slides"], start=1):
        if not isinstance(raw_slide, dict):
            raise ValueError("PPT 大纲中的页面必须是对象")
        points = raw_slide.get("key_points", [])
        if not isinstance(points, list):
            points = [str(points)]
        slides.append(
            {
                "number": raw_slide.get("number", number),
                "title": str(raw_slide.get("title", f"第 {number} 页")),
                "summary": str(raw_slide.get("summary", "")),
                "key_points": [str(point) for point in points[:5]] or ["暂无要点。"],
                "evidence": [str(item) for item in raw_slide.get("evidence", [])],
                "visual_suggestion": str(raw_slide.get("visual_suggestion", "")),
                "speaker_notes": str(raw_slide.get("speaker_notes", "")),
            }
        )
    value["slides"] = slides
    value.setdefault("title", "论文汇报")
    value.setdefault("audience", "学术汇报")
    value.setdefault("estimated_minutes", max(5, len(slides) * 2))
    value.setdefault("references", [])
    return value


def _markdown(outline: dict[str, Any]) -> str:
    lines = [f"# {outline.get('title', '论文汇报')} PPT 大纲", ""]
    lines.append(f"- 汇报对象：{outline.get('audience', '学术汇报')}")
    lines.append(f"- 建议时长：{outline.get('estimated_minutes', 15)} 分钟")
    lines.append("")
    for slide in outline["slides"]:
        lines.extend(
            [
                f"## {slide['number']}. {slide['title']}",
                "",
                f"**本页概括**：{slide['summary']}",
                "",
                "**核心要点**：",
                *[f"- {point}" for point in slide["key_points"]],
                f"\n**证据引用**：{'、'.join(slide.get('evidence', [])) or '无'}",
                f"**视觉建议**：{slide.get('visual_suggestion', '')}",
                f"**讲稿提示**：{slide.get('speaker_notes', '')}",
                "",
            ]
        )
    return "\n".join(lines)


def export_ppt_outline(
    outline: dict[str, Any], output_dir: Path
) -> tuple[Path, Path]:
    """Validate the host-provided outline and write JSON + Markdown handoff files."""
    validated = validate_outline(outline)
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "ppt_outline.json"
    markdown_path = output_dir / "ppt_outline.md"
    json_path.write_text(
        json.dumps(validated, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    markdown_path.write_text(_markdown(validated), encoding="utf-8")
    return json_path, markdown_path
