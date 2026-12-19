# -*- coding: utf-8 -*-
r"""把当前会话的 lark-cli 凭据写到 data/lark_env.json。

为什么需要它：lark-cli 不落盘凭据，全靠豆包沙箱每次会话注入的环境变量鉴权；
工作台后端是常驻进程，那份 token 会过期，之后所有飞书写入都报 not_configured。
本脚本在沙箱会话里（定时任务）跑一次，就把最新的 token/代理落到文件，
后端 app/connectors/lark.py 每次调 CLI 时会自动带上文件里的值。

用法（在沙箱里运行，需有 DOUBAO_OFFICE_* 环境变量）：
    .\.venv\Scripts\python.exe ..\..\scripts\刷新飞书凭据.py
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

API_DIR = Path(__file__).resolve().parents[1] / "services" / "api"
sys.path.insert(0, str(API_DIR))

from app.config import DATA_DIR  # noqa: E402

KEYS_PREFIX = ("DOUBAO_OFFICE_", "DOUBAO_USER_ID", "DOUBAO_SANDBOX_TYPE", "LARKSUITE_CLI_")
TARGET = os.path.join(DATA_DIR, "lark_env.json")


def main() -> int:
    env = {k: v for k, v in os.environ.items()
           if any(k.startswith(p) for p in KEYS_PREFIX)}
    if not env.get("DOUBAO_OFFICE_CLI_TOKEN"):
        print("没有拿到 DOUBAO_OFFICE_CLI_TOKEN，未写凭据（不在沙箱会话里？）")
        return 2
    tmp = TARGET + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"updated": time.time(), "env": env}, f, ensure_ascii=False)
    os.replace(tmp, TARGET)
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")

    from app.connectors import lark  # 载入新文件后做一次真实只读校验
    rec, note = lark.list_records("YOUR_TABLE_ID", limit=1)
    ok = bool(rec)
    print(f"凭据已刷新 {stamp}；校验 {'通过' if ok else '失败：' + note}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
