# -*- coding: utf-8 -*-
"""本地调度器：随后端进程常驻，按作息表在固定时刻触发采集。

为什么不用云端定时任务：采集必须读本机 cookie 并写本机库，云端任务到不了 G 盘。
调度放在后端进程里，只要工作台在跑，采集就会按时发生；每次只跑一个时刻，
用 sync 表的当日键去重，重启也不会重跑。
"""

from __future__ import annotations

import threading
import time
from datetime import datetime

from app import store
from app.config import SCHEDULE

_thread: threading.Thread | None = None
_last: dict[str, str] = {}


def start() -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _thread = threading.Thread(target=_loop, name="collect-scheduler", daemon=True)
    _thread.start()
    store.log("scheduler", "start", 0, True, "本地调度已启动")


def _loop() -> None:
    while True:
        try:
            tick()
        except Exception as e:  # 单次失败不影响下一轮
            store.log("scheduler", "tick", 0, False, str(e)[:160])
        try:                                  # 后台把飞书成绩同步到本地库
            from app import sync
            sync.tick()
        except Exception as e:
            store.log("sync", "tick", 0, False, str(e)[:160])
        time.sleep(20)


def tick(now: datetime | None = None) -> list[str] | None:
    now = now or datetime.now()
    hhmm = now.strftime("%H:%M")

    # 学生成绩预警邮件：每晚跑一次（默认 20:00，可在 notify.env 改），当日只跑一次
    try:
        from app import alert
        cfg = alert.conf()
        target = "%02d:%02d" % (int(cfg["ALERT_HOUR"]), int(cfg["ALERT_MINUTE"]))
        if hhmm == target:
            key = "alert:%s" % now.strftime("%Y-%m-%d")
            if not store.get(key)[0]:
                store.put(key, {"at": hhmm})
                alert.daily()
    except Exception as e:
        store.log("alert", "tick", 0, False, str(e)[:160])

    cmd = SCHEDULE.get(hhmm)
    if not cmd:
        return None
    # 不再按周末跳过：周末也可能排课，是否有课以当天课表为准

    key = "sched:%s:%s" % (now.strftime("%Y-%m-%d"), hhmm)
    hit, _ = store.get(key)
    if hit:
        return None
    store.put(key, {"at": hhmm, "cmd": cmd})

    from app import collect
    ok, lines = collect.run(cmd)
    store.log("schedule", cmd, len(lines), ok, " | ".join(lines)[:400])
    _last[hhmm] = " | ".join(lines)[:200]
    try:                                  # 执行完把做了什么推给老师
        from app import notify
        notify.report(cmd, ok, lines)
    except Exception as e:
        store.log("notify", cmd, 0, False, str(e)[:160])
    return lines


def slots() -> list[dict]:
    from datetime import date
    today = date.today().strftime("%Y-%m-%d")
    out = []
    for hhmm, cmd in sorted(SCHEDULE.items()):
        hit, updated = store.get("sched:%s:%s" % (today, hhmm))
        out.append({"time": hhmm, "command": cmd, "done": bool(hit),
                    "at": datetime.fromtimestamp(updated).strftime("%H:%M") if updated else None})
    return out
