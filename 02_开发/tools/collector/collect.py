# -*- coding: utf-8 -*-
"""命令行采集入口（排障/手动补采用）。

正式采集由后端进程内的本地调度器按作息表自动执行（见 app/scheduler.py）。
手动补采：cd services\api 后执行
    .\.venv\Scripts\python.exe ..\..\tools\collector\collect.py full
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "services" / "api"
sys.path.insert(0, str(ROOT))

from app import collect  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", nargs="?", default="full",
                    choices=["lessons", "sessions", "attendance", "scores", "full"])
    a = ap.parse_args()
    ok, lines = collect.run(a.command)
    for line in lines:
        print(" " + line)
    print("结果：" + ("成功" if ok else "有失败项，见上"))
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
