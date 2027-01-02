"""产物台账（manifest.json）：论文目录内每个文件的生成者、时间与内容指纹。

交接溯源的事实源：Offibot 排版用的 draft.md 是哪一版、eval.json 何时评出，
都从这里对账；宿主交接时只传论文产物目录路径，台账随目录自描述。
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from drpaper.export.naming import sanitize_filename

# 台账文件名（位于论文产物目录根）
MANIFEST_FILENAME = "manifest.json"

# 题名 slug 参与目录名的最大长度：保证路径可控，id8 才是唯一键
_SLUG_MAX_CHARS = 40


def paper_dir_name(paper_id: str, title: str) -> str:
    """论文产物目录名：`<id8>-<题名slug>`；id8 唯一，slug 仅给人读。

    目录名一经确定不再随题目改名（slug 截断后去尾随空格与点）。
    """
    slug = sanitize_filename(title)[:_SLUG_MAX_CHARS].rstrip(" .")
    return f"{paper_id}-{slug or '未命名论文'}"


def record(
    paper_dir: Path,
    tool: str,
    files: dict[str, Path],
    *,
    paper_id: str = "",
    title: str = "",
    extra: dict[str, Any] | None = None,
) -> Path:
    """把本次产出的文件登记进台账并回写，返回 manifest.json 路径。

    files 为 {登记名: 实际路径}；同名条目按最近一次产出覆盖（tool/at/sha256）。
    extra 为本批条目的附加字段（图表条目带 kind/handle/data_sha256，
    条目 schema 见 DrPaperSeed docs/contracts/figbot-interface.md §7），
    旧读者忽略新字段即向后兼容。
    """
    manifest_path = paper_dir / MANIFEST_FILENAME
    manifest: dict = {"paper_id": paper_id, "title": title, "artifacts": {}}
    if manifest_path.exists():
        try:
            existing = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(existing, dict):
                manifest.update(existing)
                if not isinstance(manifest.get("artifacts"), dict):
                    manifest["artifacts"] = {}
        except ValueError:
            pass  # 台账损坏时按新建处理，不阻塞产物落盘
    if paper_id:
        manifest["paper_id"] = paper_id
    if title:
        manifest["title"] = title
    manifest.setdefault("created_at", _now())
    for name, path in files.items():
        entry: dict[str, Any] = {
            "tool": tool,
            "at": _now(),
            "sha256": _fingerprint(path),
        }
        if extra:
            entry.update(extra)
        manifest["artifacts"][name] = entry
    paper_dir.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return manifest_path


def _fingerprint(path: Path) -> str:
    """文件内容 sha256 前 8 位；文件缺失时留空，不阻塞登记。"""
    if not path.is_file():
        return ""
    return hashlib.sha256(path.read_bytes()).hexdigest()[:8]


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")
