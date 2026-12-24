"""首次配置向导测试：逐字段引导写入 .env、必填留空回退模板（不触碰真实 .env）。"""

from __future__ import annotations

import builtins
from pathlib import Path

import pytest

from drpaper.app import config


def _with_env_path(monkeypatch, tmp_path: Path, choice: int = 0) -> Path:
    env_path = tmp_path / ".env"
    monkeypatch.setattr(config, "ENV_PATH", env_path)
    # 向导第一步是按键式选择菜单（msvcrt），测试环境直接注入选择结果
    monkeypatch.setattr(
        "drpaper.app.selector.select_option",
        lambda title, options: choice,
    )
    return env_path


def _feed(monkeypatch, answers: list[str]) -> None:
    """把 input() 改成按序返回预置回答，耗尽后视为 EOF（留空）。"""
    queue = list(answers)

    def fake_input(_prompt: str) -> str:
        if not queue:
            raise EOFError
        return queue.pop(0)

    monkeypatch.setattr(builtins, "input", fake_input)


def test_wizard_writes_openai_env_and_returns_true(monkeypatch, tmp_path):
    env_path = _with_env_path(monkeypatch, tmp_path)
    _feed(monkeypatch, ["sk-test-123", "gpt-4o-mini", "https://api.example.com/v4"])
    assert config.interactive_setup() is True
    text = env_path.read_text(encoding="utf-8")
    assert "CURRENT_MODEL=gpt-4o-mini" in text
    assert "OPENAI_API_KEY=sk-test-123" in text
    assert "OPENAI_BASE_URL=https://api.example.com/v4" in text
    assert "# ANTHROPIC_API_KEY=" in text  # 未选的密钥以注释占位


def test_wizard_blank_base_url_comments_it_out(monkeypatch, tmp_path):
    env_path = _with_env_path(monkeypatch, tmp_path, choice=1)  # 选 Anthropic
    _feed(monkeypatch, ["ak-anthropic", "claude-sonnet-4-5", ""])
    assert config.interactive_setup() is True
    text = env_path.read_text(encoding="utf-8")
    assert "ANTHROPIC_API_KEY=ak-anthropic" in text
    assert "# OPENAI_API_KEY=" in text
    assert "\nANTHROPIC_BASE_URL=" not in text  # 留空 → 注释占位，不产生空值行
    assert "# ANTHROPIC_BASE_URL=" in text


def test_wizard_blank_required_field_falls_back_to_template(monkeypatch, tmp_path):
    env_path = _with_env_path(monkeypatch, tmp_path)
    _feed(monkeypatch, ["1", "", "gpt-4o-mini"])  # 密钥留空 → 放弃
    assert config.interactive_setup() is False
    text = env_path.read_text(encoding="utf-8")
    assert "CURRENT_MODEL=" in text  # 模板已生成，值留空
    assert "OPENAI_API_KEY=" in text


def test_wizard_ctrl_c_counts_as_blank(monkeypatch, tmp_path):
    env_path = _with_env_path(monkeypatch, tmp_path)

    def fake_input(_prompt: str) -> str:
        raise KeyboardInterrupt

    monkeypatch.setattr(builtins, "input", fake_input)
    assert config.interactive_setup() is False
    assert (tmp_path / ".env").exists()  # 模板兜底
