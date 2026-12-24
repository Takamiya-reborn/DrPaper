"""程序入口：exe 打包（package.spec 的 Analysis 指向本文件）与 `python -m drpaper` 共用。"""

from drpaper.app.cli import main

if __name__ == "__main__":
    main()
