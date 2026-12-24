"""终端输入框：多行粘贴、跨会话历史、斜杠命令补全。

体验对齐 Claude Code 的输入框：整段论文原文可直接粘贴（含换行），
↑/↓ 翻历史，"/" 触发命令补全，Enter 提交、行尾 \ 或 Alt+Enter 换行。
prompt_toolkit 缺失（极端终端/打包裁剪）时退回原生 input()，功能不缺失、
只降级体验。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

# 斜杠命令注册表：名称 → 说明（/help 渲染与补全提示共用）
SLASH_COMMANDS: dict[str, str] = {
    "/help": "显示帮助与斜杠命令",
    "/clear": "清屏（不影响会话）",
    "/exit": "退出 DrPaper（等价 Ctrl+D）",
}


class InputCancelled(Exception):
    """用户按 Ctrl+C 放弃当前输入（不清空会话）。"""


class ExitInput(Exception):
    """用户按 Ctrl+D 或 /exit 请求退出程序。"""


def parse_slash(text: str) -> str | None:
    """识别斜杠命令：完整匹配注册表条目时返回命令名，否则 None（按普通消息进 agent）。"""
    return text.strip() if text.strip() in SLASH_COMMANDS else None


def _fallback_hint() -> None:
    print("[提示] 当前终端不支持增强输入，已降级（无多行编辑/历史/补全）")


class LegacyInput:
    """原生 input() 兜底：接口与 InputBox 一致，无历史与多行能力。"""

    def __init__(self, history_path: Path | None = None) -> None:
        _fallback_hint()

    def read(self) -> str:
        try:
            return input("\n你> ")
        except KeyboardInterrupt as exc:
            raise InputCancelled from exc
        except EOFError as exc:
            raise ExitInput from exc


class InputBox:
    """prompt_toolkit 输入框：多行、历史、补全。"""

    def __init__(self, history_path: Path | None = None) -> None:
        from prompt_toolkit.history import FileHistory
        from prompt_toolkit.key_binding import KeyBindings
        from prompt_toolkit.keys import Keys
        from prompt_toolkit.shortcuts import PromptSession

        bindings = KeyBindings()

        @bindings.add(Keys.Enter)
        def _submit(event: Any) -> None:  # noqa: ANN401 - prompt_toolkit 事件类型
            buffer = event.current_buffer
            text = buffer.text
            if not text.strip():
                return  # 空输入不提交，也不清空用户正在编辑的内容
            if text.endswith("\\"):
                # 行尾 \：折行续写，剥掉反斜杠
                buffer.text = text[:-1]
                buffer.insert_text("\n", cleanup=False)
                return
            buffer.validate_and_handle()

        @bindings.add(Keys.Escape, Keys.Enter)
        def _soft_newline(event: Any) -> None:  # noqa: ANN401
            event.current_buffer.insert_text("\n", cleanup=False)

        self._session = PromptSession(
            message="你> ",
            multiline=True,
            key_bindings=bindings,
            history=FileHistory(str(history_path)) if history_path else None,
            completer=_SlashCompleter(),
            complete_while_typing=True,
            prompt_continuation="…> ",
        )

    def read(self) -> str:
        try:
            return self._session.prompt()
        except KeyboardInterrupt as exc:
            raise InputCancelled from exc
        except EOFError as exc:
            raise ExitInput from exc


class _SlashCompleter:
    """/ 开头时补全斜杠命令；其余输入不弹补全，避免干扰论文粘贴。"""

    def get_completions(self, document: Any, _event: Any) -> Any:  # noqa: ANN401
        from prompt_toolkit.completion import Completion

        text = document.text_before_cursor
        if not text.startswith("/"):
            return
        for name, description in SLASH_COMMANDS.items():
            if name.startswith(text):
                yield Completion(name, display_meta=description)


def make_input_box(history_path: Path | None) -> LegacyInput | InputBox:
    """构造输入框：优先 prompt_toolkit，构造失败（未安装或终端不支持）退回原生 input()。

    输入体验是尽力而为的：mintty/重定向等无 Windows 控制台缓冲区的环境
    会在 PromptSession 构造时抛异常，降级后功能不缺失。
    """
    try:
        return InputBox(history_path)
    except Exception:  # noqa: BLE001 - 输入体验降级不应阻塞启动
        return LegacyInput(history_path)
