"""SkillManager 测试：两级目录合并、同名覆盖、按需加载去重与路径安全。"""

from __future__ import annotations

from pathlib import Path

import pytest

from drpaper.skills.manager import SkillManager


def make_manager(tmp_path: Path, user_override: bool = False) -> SkillManager:
    base = tmp_path / "builtin"
    review = base / "review"
    review.mkdir(parents=True)
    (review / "SKILL.md").write_text(
        "---\nname: review-skill\ndescription: 内置审校\n---\n内置正文",
        encoding="utf-8",
    )
    user = tmp_path / "user"
    extra = user / "extra"
    extra.mkdir(parents=True)
    (extra / "SKILL.md").write_text(
        "---\nname: extra-skill\ndescription: 用户技能\n---\n用户正文",
        encoding="utf-8",
    )
    (extra / "references").mkdir()
    (extra / "references" / "notes.md").write_text("参考笔记", encoding="utf-8")
    if user_override:
        (user / "review").mkdir()
        (user / "review" / "SKILL.md").write_text(
            "---\nname: review-skill\ndescription: 用户覆盖审校\n---\n用户覆盖正文",
            encoding="utf-8",
        )
    invalid = user / "broken"
    invalid.mkdir()
    (invalid / "SKILL.md").write_text("没有 frontmatter", encoding="utf-8")
    return SkillManager(base_dir=base, user_dir=user)


def test_index_lists_both_levels(tmp_path):
    index = make_manager(tmp_path).index_prompt()
    assert "review-skill" in index and "extra-skill" in index
    assert "broken" not in index  # 无 frontmatter 的跳过


def test_load_builtin_and_user_skill(tmp_path):
    mgr = make_manager(tmp_path)
    assert mgr.load("review-skill") == "内置正文"
    assert mgr.load("extra-skill") == "用户正文"


def test_user_overrides_builtin(tmp_path):
    mgr = make_manager(tmp_path, user_override=True)
    assert mgr.load("review-skill") == "用户覆盖正文"


def test_load_once_dedups_full_body(tmp_path):
    mgr = make_manager(tmp_path)
    assert mgr.load_once("review-skill") == "内置正文"
    assert "已在本会话上下文" in mgr.load_once("review-skill")
    # 参考文件不去重
    assert mgr.load_once("extra-skill", "notes.md") == "参考笔记"
    assert mgr.load_once("extra-skill", "notes.md") == "参考笔记"


def test_reset_allows_reload(tmp_path):
    mgr = make_manager(tmp_path)
    mgr.load_once("review-skill")
    mgr.reset()
    assert mgr.load_once("review-skill") == "内置正文"


def test_unknown_skill_raises(tmp_path):
    with pytest.raises(KeyError):
        make_manager(tmp_path).load("no-such-skill")


def test_reference_path_escape_rejected(tmp_path):
    with pytest.raises(ValueError):
        make_manager(tmp_path).load("extra-skill", "../secret.md")
