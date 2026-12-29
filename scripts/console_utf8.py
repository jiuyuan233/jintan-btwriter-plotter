"""让控制台在非 UTF-8 区域（例如英文版 Windows 的 cp1252 / 中文版 GBK）
也能安全打印中文，避免 UnicodeEncodeError。

用法: 在脚本开头 `import console_utf8`, 或调用 console_utf8.setup()。
"""

from __future__ import annotations

import sys


def setup() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            # Python 3.7+ 支持 reconfigure
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    # 某些环境（如 Windows 控制台）还需要把错误处理设为 replace
    try:
        sys.stdout.reconfigure(errors="replace")
        sys.stderr.reconfigure(errors="replace")
    except Exception:
        pass
