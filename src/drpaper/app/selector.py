"""终端交互组件：Vite 风格的选择菜单与文本输入。

选择菜单：↑/↓ 移动高亮（青色 ❯ 光标）、数字键直达、Enter 确认、Esc 取消；
文本输入：prompt_toolkit 增强（密码掩码、粘贴友好），不可用时退回 input()。
颜色仅在连接真实终端时启用，重定向/管道下退化为纯文本。
"""

from __future__ import annotations

import sys

# ANSI 颜码：仅终端连接时生效，管道/重定向输出保持纯文本
_CYAN = "\033[96m"
_GREEN = "\033[92m"
_BOLD = "\033[1m"
_RESET = "\033[0m"


def _color(text: str, code: str) -> str:
    return f"{code}{text}{_RESET}" if sys.stdout.isatty() else text


def _question(label: str) -> str:
    """Vite 风格的问句前缀：绿色 ? + 原文。"""
    return f"{_color('?', _GREEN)} {label}"


def success(text: str) -> None:
    """绿色 ✔ 完成提示（终端未连接时退化为纯文本）。"""
    print(f"{_color('✔', _GREEN)} {text}")


def select_option(title: str, options: list[str]) -> int:
    """Vite 风格选择菜单，返回选中项下标；取消（Ctrl+C / Esc）抛 KeyboardInterrupt。"""
    if sys.platform != "win32":
        return _select_by_number(title, options)

    print(_question(f"{title}（↑/↓ 移动，回车确认）"), flush=True)
    selected = 0
    drawn = False

    def draw() -> None:
        """重绘选项区：非首次绘制前先把光标移回选项首行。"""
        nonlocal drawn
        if drawn:
            sys.stdout.write(f"\033[{len(options)}A")
        for i, option in enumerate(options):
            if i == selected:
                cursor = _color("❯", _CYAN) + " "
                line = _color(option, f"{_CYAN}{_BOLD}")
            else:
                cursor = "  "
                line = option
            sys.stdout.write(f"\033[2K{cursor}{line}\r\n")
        sys.stdout.flush()
        drawn = True

    while True:
        draw()
        key = _read_key()
        if key == "up":
            selected = (selected - 1) % len(options)
        elif key == "down":
            selected = (selected + 1) % len(options)
        elif key == "enter":
            print()
            return selected
        elif isinstance(key, int) and 1 <= key <= len(options):  # 数字键直达
            print()
            return key - 1
        elif key == "quit":
            raise KeyboardInterrupt


def _read_key() -> str | int:
    """读取一个按键，返回 up / down / enter / quit / 1~9（数字直达）；其余忽略。"""
    import msvcrt

    key = msvcrt.getch()
    if key in (b"\x00", b"\xe0"):  # 功能键前缀，第二个字节才是键值
        key = msvcrt.getch()
        return {"H": "up", "P": "down"}.get(key.decode("ascii", errors="ignore"), "")
    if key in (b"\r", b"\n", b" "):
        return "enter"
    if key == b"\x1b":
        return "quit"
    if key == b"\x03":  # Ctrl+C 在 getch 下不会自动抛出，需显式处理
        raise KeyboardInterrupt
    if b"1" <= key <= b"9":
        return int(key) - ord("0")
    return ""


def ask_text(label: str, password: bool = False) -> str:
    """单行文本输入：prompt_toolkit 增强不可用时退回原生 input()。

    返回去空白后的内容；Ctrl+C / Ctrl+D 返回空串（留空语义由调用方定义）。
    """
    suffix = "（回车留空）"
    try:
        from prompt_toolkit import prompt as pt_prompt
        from prompt_toolkit.formatted_text import ANSI

        return pt_prompt(ANSI(_question(f"{label}{suffix}：")), password=password).strip()
    except Exception:  # noqa: BLE001 - 未安装/无控制台缓冲区等环境退回 input()
        pass
    try:
        return input(f"{_question(label + suffix)}：").strip()
    except (EOFError, KeyboardInterrupt):
        return ""


def _select_by_number(title: str, options: list[str]) -> int:
    """非 Windows 的退化实现：列出序号，输入数字选择。"""
    print(_question(title))
    for i, option in enumerate(options, 1):
        print(f"  {i}. {option}")
    while True:
        raw = input("输入序号选择: ").strip()
        if raw.isdigit() and 1 <= int(raw) <= len(options):
            return int(raw) - 1
