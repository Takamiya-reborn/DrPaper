"""配置加载测试：模板生成、provider 识别与 load_config（不触碰真实 .env）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from drpaper.app import config


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch, tmp_path):
    """隔离真实环境变量与运行目录 .env，测试互不污染。"""
    monkeypatch.setattr(config, "ENV_PATH", tmp_path / ".env")
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "CURRENT_MODEL",
                 "OPENAI_BASE_URL", "ANTHROPIC_BASE_URL", "DRPAPER_OUTPUT_DIR"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


def test_template_generated_when_missing(tmp_path):
    config.ENV_PATH = tmp_path / ".env"
    assert config._ensure_env_template() is True
    text = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "CURRENT_MODEL=" in text
    assert "OPENAI_API_KEY=" in text
    # 已存在时不再生成
    assert config._ensure_env_template() is False


def test_provider_detection(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    assert config.configured_providers() == ["openai"]

    monkeypatch.setenv("ANTHROPIC_API_KEY", "ak-test")
    assert config.configured_providers() == ["openai", "anthropic"]


def test_load_config_openai(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("CURRENT_MODEL", "gpt-4o-mini")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.example.com/v1")
    cfg = config.load_config()
    assert cfg.provider == "openai"
    assert cfg.model == "gpt-4o-mini"
    assert cfg.base_url == "https://api.example.com/v1"


def test_load_config_anthropic(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ak-test")
    monkeypatch.setenv("CURRENT_MODEL", "claude-sonnet-4-5")
    cfg = config.load_config()
    assert cfg.provider == "anthropic"
    assert cfg.model == "claude-sonnet-4-5"


def test_load_config_requires_model(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    with pytest.raises(SystemExit, match="CURRENT_MODEL"):
        config.load_config()


def test_load_config_requires_key(monkeypatch):
    with pytest.raises(SystemExit, match="API"):
        config.load_config()


def test_load_config_ambiguous_provider(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ak-test")
    with pytest.raises(SystemExit, match="多个 API 密钥"):
        config.load_config()


def test_load_config_explicit_provider(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ak-test")
    monkeypatch.setenv("CURRENT_MODEL", "gpt-4o-mini")
    # 显式 provider 绕过多密钥歧义
    cfg = config.load_config(provider="openai")
    assert cfg.provider == "openai"
