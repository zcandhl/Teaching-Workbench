# -*- coding: utf-8 -*-
"""外部系统连接状态汇总。

口径（与工作台「只读本地库」一致）：**默认零网络**，只看本地镜像的新鲜度。
- 飞书表格：看最后一次同步日志（sync）的时间与结果，不实时探测令牌；
- 学习通：看本地课表的最后更新时间；
- 校友邦：看专用浏览器 9222 是否在监听（本机 socket，毫秒级）；
首页每次加载都不再打外网，/health 从几十秒降到毫秒级。

需要真探一次外部系统时用 /health?refresh=1（registry.snapshot(refresh=True)），
单次探测硬超时 8 秒，超时返回上次结果。
"""

import threading
import time
from datetime import datetime

from app import store
from app.config import FEISHU_WEBHOOK
from app.connectors import chaoxing, lark, xyb

_TTL = 120
PROBE_TIMEOUT = 8
_CACHE: tuple[float, list[dict]] = (0.0, [])
_BOX: dict = {"running": False}


def snapshot(refresh: bool = False) -> list[dict]:
    if refresh:
        items = _probe_guarded(PROBE_TIMEOUT) or _local()
        globals()["_CACHE"] = (time.time(), items)
        return items
    ts, cached = _CACHE
    if cached and time.time() - ts < _TTL:
        return cached
    items = _local()
    globals()["_CACHE"] = (time.time(), items)
    return items


def _ago(ts: float) -> str:
    if not ts:
        return "从未"
    mins = int((time.time() - ts) / 60)
    if mins < 1:
        return "刚刚"
    if mins < 60:
        return f"{mins} 分钟前"
    if mins < 1440:
        return f"{mins // 60} 小时前"
    return f"{mins // 1440} 天前"


def _local() -> list[dict]:
    """纯本地：不发任何网络请求。"""
    now = datetime.now().strftime("%H:%M:%S")
    out: list[dict] = []

    # 学习通：本地课表新鲜度
    lat = store.last_lesson_at()
    out.append({"system": "学习通", "ok": bool(lat),
                "detail": f"本地课表 · {_ago(lat)}更新（只读本地）" if lat else "本地还没有课表镜像",
                "level": "ok" if lat else "warn", "checkedAt": now})

    # 飞书：最后一次同步日志
    log = store.last_log("sync")
    if log:
        ok = bool(log.get("ok"))
        out.append({"system": "飞书表格", "ok": ok,
                    "detail": f"本地镜像 · {_ago(float(log.get('at') or 0))}同步"
                              + ("" if ok else "（上次失败，需要时点「同步数据」）"),
                    "level": "ok" if ok else "warn", "checkedAt": now})
    else:
        out.append({"system": "飞书表格", "ok": False, "detail": "还没有同步记录",
                    "level": "warn", "checkedAt": now})

    up = xyb.available()
    out.append({"system": "校友邦", "ok": up,
                "detail": "已连接（专用浏览器只读周志）" if up else "专用浏览器未启动（9222 未监听）",
                "level": "ok" if up else "warn", "checkedAt": now})
    out.append({"system": "课前提醒", "ok": bool(FEISHU_WEBHOOK),
                "detail": "Webhook 已配置" if FEISHU_WEBHOOK else "Webhook 未配置（P5）",
                "level": "ok" if FEISHU_WEBHOOK else "warn", "checkedAt": now})
    return out


def _probe_guarded(timeout: float = PROBE_TIMEOUT) -> list[dict]:
    """真探一次外部系统，硬超时后返回空列表（调用方退到本地口径）。"""
    box: dict = {}

    def run():
        try:
            box["items"] = _probe()
        except Exception as e:  # noqa: BLE001
            box["error"] = str(e)[:120]

    threading.Thread(target=run, name="registry-probe", daemon=True).start()
    deadline = time.time() + timeout
    while time.time() < deadline:
        if box.get("items") or box.get("error"):
            break
        time.sleep(0.2)
    return box.get("items") or []


def _probe() -> list[dict]:
    login = chaoxing.check_login()
    cli_ok, cli_detail = lark.available()
    if cli_ok:
        lark_ok, lark_detail = lark.probe()
        if lark_ok:
            age, _ = lark.credential_age()
            lark_detail = "已连接（多维表格可读）" if age < 0 else f"已连接（可读多维表格 · 令牌 {age} 分钟前注入）"
            level = "ok"
        else:
            lark_detail = f"登录态不可用：{lark_detail}"
            level = "warn"
    else:
        lark_ok, lark_detail, level = False, cli_detail, "bad"
    up = xyb.available()
    now = datetime.now().strftime("%H:%M:%S")
    return [
        {"system": "学习通", "ok": login.get("ok"), "detail": login.get("detail", ""),
         "level": login.get("level", "warn"), "checkedAt": now},
        {"system": "飞书表格", "ok": lark_ok, "detail": lark_detail,
         "level": level, "checkedAt": now},
        {"system": "校友邦", "ok": up,
         "detail": "已连接（专用浏览器只读周志）" if up else "专用浏览器未启动（9222 未监听）",
         "level": "ok" if up else "warn", "checkedAt": now},
        {"system": "课前提醒", "ok": bool(FEISHU_WEBHOOK),
         "detail": "Webhook 已配置" if FEISHU_WEBHOOK else "Webhook 未配置（P5）",
         "level": "ok" if FEISHU_WEBHOOK else "warn", "checkedAt": now},
    ]
