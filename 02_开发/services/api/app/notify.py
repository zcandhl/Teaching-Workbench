# -*- coding: utf-8 -*-
"""把自动调度的执行结果推给老师本人（飞书自助会话）。

每次本地调度跑完（建签到 / 采集考勤 / 课后校验），把结果一行一条发到
老师自己的飞书会话里，做到"执行完就知道做了什么"。
推送失败不影响主流程，只写日志。
"""

from __future__ import annotations

import shutil
import subprocess
import time
from datetime import datetime

from app import store
from app.connectors import lark

OPEN_ID = "ou_your_open_id_placeholder"   # 老师本人
TITLES = {
    "sign": "建签到",
    "sign_dry": "建签到（预演）",
    "attendance": "考勤采集",
    "verify": "课后校验",
    "full": "课表/场次刷新",
}

# 老师要求：考勤模板与签到结果不推飞书，直接在豆包对话窗口播报。
# 改为 True 可恢复飞书推送。
PUSH_ENABLED = False


def send(text: str, key: str | None = None, timeout: int = 45) -> tuple[bool, str]:
    # 用 lark 模块自己的定位逻辑：后端进程的 PATH 里通常没有 lark-cli，
    # 这里必须走 available() 的多路径探测，否则每次都会“本机未找到 lark-cli”。
    ok, exe = lark.available()
    if not ok:
        return False, exe
    cmd = [exe, "im", "+messages-send", "--user-id", OPEN_ID,
           "--text", text, "--as", "user"]
    if key:
        cmd += ["--idempotency-key", key[:50]]
    last = ""
    for attempt in range(3):      # 服务端偶发 invalid_response，重试即可
        try:
            with lark._CLI_LOCK:          # 与表格读写串行，避免争抢 token
                r = subprocess.run(cmd, capture_output=True, text=True,
                                   encoding="utf-8", timeout=timeout)
        except Exception as e:
            return False, f"推送失败：{e}"
        if r.returncode == 0:
            return True, "ok"
        last = (r.stderr or r.stdout or f"exit {r.returncode}")[:200].replace("\n", " ")
        if attempt < 2:
            time.sleep(1.2)
    return False, last


def _phrase(line: str) -> str:
    """从采集行里抠出标准那句话（“{班}，{节}，《{课程}》，应到… 实到…。…”）。

    采集行形如「计网25级02班 3-4节 37 人：计网25级02班，3-4节，…；已同步飞书」，
    推送时只留冒号后面那句话，老师看到的才是固定模板。
    """
    line = " ".join(str(line).split())
    if "《" not in line:
        return ""
    i = line.rfind("：", 0, line.find("《")) + 1
    j = line.find("；", line.find("《"))
    out = line[i: j if j > 0 else len(line)].strip()
    return out if out.endswith("。") else out + "。"


def report(command: str, ok: bool, lines: list[str]) -> None:
    """把一次调度结果整理成一条飞书消息发出。"""
    now = datetime.now()
    title = TITLES.get(command, command)

    if command == "attendance":
        # 考勤采集：只推标准考勤模板行，没课/没有进行中场次就不打扰
        phrases = [p for p in (_phrase(ln) for ln in (lines or [])) if p]
        fails = [" ".join(str(ln).split()) for ln in (lines or [])
                 if "失败" in str(ln) or "异常：" in str(ln)]
        if not phrases and not fails:
            return
        head = f"【考勤数据 {now.strftime('%m-%d %H:%M')}】" + ("有异常" if fails else "")
        body = [head, *phrases[:6], *[f"失败：{f[:120]}" for f in fails[:4]]]
    else:
        bad = any("失败" in str(ln) or "异常：" in str(ln) for ln in (lines or []))
        ok = bool(ok) and not bad
        head = f"【考勤自动调度 {now.strftime('%H:%M')} · {title}】{'完成' if ok else '有异常'}"
        body = [head]
        for ln in (lines or [])[:8]:
            ln = " ".join(str(ln).split())
            body.append(ln[:160])
    text = "\n".join(body)
    if not PUSH_ENABLED:
        store.log("notify", command, 0, True, "飞书推送已关闭，仅在豆包窗口播报")
        return
    key = f"att-{now.strftime('%Y%m%d')}-{now.strftime('%H%M')}-{command}"
    good, note = send(text, key=key)
    store.log("notify", command, 1 if good else 0, good, note[:160])
