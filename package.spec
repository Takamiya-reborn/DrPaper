# PyInstaller 打包配置（单 exe 发布）：`uv run pyinstaller package.spec --noconfirm`
# onefile 模式：全部依赖打进 dist/drpaper.exe，用户拿到单个文件即用；
# 代价是每次启动要解压到临时目录，冷启动比目录模式慢数秒。
import os

from PyInstaller.utils.hooks import collect_data_files

block_cipher = None
ROOT = os.path.abspath(SPECPATH)

datas = [
    # 内置 skills 的 SKILL.md 与 references，运行时由 SkillManager 按路径读取
    (os.path.join(ROOT, "src", "drpaper", "skills", "builtin"), "drpaper/skills/builtin"),
    # 内置排版样式档案 YAML，运行时由 load_profile 按路径读取
    (os.path.join(ROOT, "src", "drpaper", "export", "profiles"), "drpaper/export/profiles"),
    # 内置检索源配置，运行时由 load_sources_config 按路径读取
    (os.path.join(ROOT, "src", "drpaper", "literature", "sources.yaml"), "drpaper/literature"),
    # 内置评估配置与基线，运行时由 eval.config 按路径读取
    (os.path.join(ROOT, "src", "drpaper", "eval", "eval.yaml"), "drpaper/eval"),
    (os.path.join(ROOT, "src", "drpaper", "eval", "baseline.yaml"), "drpaper/eval"),
    # python-docx 的默认模板 docx、openai / anthropic 的接口数据文件、
    # 公式转换库的符号表（latex2mathml 的 unimathsymbols.txt 缺失会启动即崩）
    *collect_data_files("docx"),
    *collect_data_files("openai"),
    *collect_data_files("anthropic"),
    *collect_data_files("latex2mathml"),
    *collect_data_files("mathml2omml"),
]

hiddenimports = []

a = Analysis(
    [os.path.join(ROOT, "src", "drpaper", "__main__.py")],
    pathex=[os.path.join(ROOT, "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    cipher=block_cipher,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

# onefile：binaries/datas 全部并入 EXE，不产生 COLLECT 目录
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="drpaper",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,  # CLI REPL，需要保留控制台
    icon=None,
)
