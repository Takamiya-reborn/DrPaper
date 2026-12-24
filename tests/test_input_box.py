"""终端输入框测试：斜杠命令识别、兜底输入行为与帮助文本一致性。"""

from __future__ import annotations

import builtins

import pytest

from drpaper.app.input_box import (
    SLASH_COMMANDS,
    ExitInput,
    InputCancelled,
    LegacyInput,
    parse_slash,
)


def test_parse_slash_matches_registry_entries_only():
    assert parse_slash("/help") == "/help"
    assert parse_slash("  /clear  ") == "/clear"
    # 带参数、未知命令、普通消息都不算命令
    assert parse_slash("/help me") is None
    assert parse_slash("/unknown") is None
    assert parse_slash("帮我写篇论文") is None
    assert parse_slash("") is None


def test_slash_commands_all_have_description():
    assert SLASH_COMMANDS, "注册表不应为空"
    assert all(desc.strip() for desc in SLASH_COMMANDS.values())


def test_legacy_input_maps_ctrl_c_and_eof():
    box = LegacyInput()

    def fake_input(_prompt: str) -> str:
        raise KeyboardInterrupt

    original = builtins.input
    builtins.input = fake_input
    try:
        with pytest.raises(InputCancelled):
            box.read()
    finally:
        builtins.input = original

    def fake_eof(_prompt: str) -> str:
        raise EOFError

    builtins.input = fake_eof
    try:
        with pytest.raises(ExitInput):
            box.read()
    finally:
        builtins.input = original


def test_make_input_box_returns_usable_reader():
    from drpaper.app.input_box import make_input_box

    box = make_input_box(history_path=None)
    assert hasattr(box, "read")
