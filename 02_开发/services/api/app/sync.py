# -*- coding: utf-8 -*-
"""飞书 → 本地库的后台同步（ETL）。

页面只读本地库；读飞书只发生在两处：
- 用户点「刷新飞书 / 同步数据」时立即同步一次；
- 可选的后台定时同步（默认关闭：INTERVAL=0）。

为什么默认关闭：lark-cli 的登录态是豆包会话按次注入的短期令牌，常驻后端拿不到新
令牌，自动同步只会每 5 分钟白等 10 多秒再失败（日志刷屏、页面变慢，还容易被飞书
限频）。要定时同步就把 WORKBENCH_SYNC_INTERVAL 设成秒数，并在同环境注入新令牌。
"""

from __future__ import annotations

import logging
import os
import threading
import time
from datetime import datetime

from app import store

INTERVAL = int(os.getenv("WORKBENCH_SYNC_INTERVAL", "0"))
MIN_GAP = 60            # 两次同步的最小间隔，防止页面狂刷

# 考勤单独一档（默认关闭）；考勤随 22:00 全量同步一起跑，够用。
# 要单独一档就设 WORKBENCH_ATT_SYNC=1 + WORKBENCH_ATT_SYNC_AT=20:00
ATT_AT = os.getenv("WORKBENCH_ATT_SYNC_AT", "20:00")
ATT_AT_ON = os.getenv("WORKBENCH_ATT_SYNC", "0") not in ("0", "false", "False")

# 全量定点同步（默认 22:15：等 22:00 的 verify 重算并写完飞书后再读回本地，避免读到旧值）
DAILY_AT = os.getenv("WORKBENCH_DAILY_SYNC_AT", "22:15")
DAILY_ON = os.getenv("WORKBENCH_DAILY_SYNC", "1") not in ("0", "false", "False")
_log = logging.getLogger("sync")

_lock = threading.Lock()
_state = {"at": 0.0, "ok": None, "note": "", "ms": 0, "running": False, "source": "none"}


def _fmt(t: float) -> str:
    return datetime.fromtimestamp(t).strftime("%m-%d %H:%M") if t else "尚未同步"


def status() -> dict:
    return {"at": _state["at"], "atText": _fmt(_state["at"]),
            "ok": _state["ok"], "note": _state["note"], "ms": _state["ms"],
            "running": _state["running"], "source": _state["source"],
            "interval": INTERVAL,
            "attOn": ATT_AT_ON, "attAt": ATT_AT,
            "dailyOn": DAILY_ON, "dailyAt": DAILY_AT,
            "nextAtt": _next_slot_text(ATT_AT, "att", ATT_AT_ON),
            "nextDaily": _next_slot_text(DAILY_AT, "daily", DAILY_ON)}


def _next_slot_text(at_text: str, mode: str, on: bool) -> str:
    if not on:
        return "已关闭"
    from datetime import timedelta
    now = datetime.now()
    try:
        hh, mm = [int(x) for x in at_text.split(":")[:2]]
    except Exception:  # noqa: BLE001
        return "配置错误"
    t = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if now >= t and store.count_log_since("sync", mode, t.timestamp()):
        t = t + timedelta(days=1)
    elif now >= t:
        pass
    return t.strftime("%m-%d %H:%M")


def sync_all(reason: str = "manual", min_gap: float = 0) -> dict:
    """同步成绩三块（实操矩阵 / 综合成绩 / 课堂表现）。返回本次结果，不抛异常。"""
    if min_gap and time.time() - _state["at"] < min_gap:
        return {"ok": True, "skipped": True, "note": "刚刚同步过", "atText": _fmt(_state["at"])}
    if not _lock.acquire(blocking=False):
        return {"ok": False, "skipped": True, "note": "同步进行中，稍后再试"}
    t0 = time.time()
    _state.update(running=True, source=reason)
    lines: list[str] = []
    ok_all = True
    try:
        from app import routes          # 复用端点的“回源 + 落库”逻辑，避免两套实现
        from app.connectors import lark
        try:
            items, note_s, _src = lark.attendance_sessions(True)
            if items:
                store.upsert_sessions(items, source="sync")
                lines.append(f"考勤场次 {len(items)} 场")
            else:
                ok_all = False
                lines.append(f"考勤场次失败：{note_s}")
        except Exception as e:
            ok_all = False
            lines.append(f"考勤场次失败：{str(e)[:80]}")
        try:
            lines.append(_sync_att_bad())
        except Exception as e:
            ok_all = False
            lines.append(f"考勤异常失败：{str(e)[:60]}")
        try:
            s = routes.scores(cls="", force=True)
            ok_s = s.get("source") in ("live", "cache")
            lines.append("实操 %s" % (s.get("note") or s.get("error") or "已完成"))
            ok_all &= ok_s
        except Exception as e:
            ok_all = False
            lines.append(f"实操失败：{str(e)[:80]}")
        try:
            m = routes.scores_summary(cls="", force=True)
            ok_m = bool(m.get("ok")) and m.get("source") != "db"
            lines.append("综合 %s" % (m.get("note") or m.get("error") or "已完成"))
            ok_all &= ok_m
        except Exception as e:
            ok_all = False
            lines.append(f"综合失败：{str(e)[:80]}")
        try:
            c = routes.scores_classroom(cls="", limit=100000, force=True)
            ok_c = bool(c.get("ok")) and c.get("source") != "db"
            lines.append("课堂表现 %s" % (c.get("note") or c.get("error") or "已完成"))
            ok_all &= ok_c
        except Exception as e:
            ok_all = False
            lines.append(f"课堂表现失败：{str(e)[:80]}")
        try:
            lines.append(_sync_contacts())
        except Exception as e:
            lines.append(f"学生邮箱失败：{str(e)[:60]}")
    finally:
        ms = int((time.time() - t0) * 1000)
        note = " | ".join(lines)[:300]
        _state.update(at=time.time(), ok=ok_all, note=note, ms=ms, running=False)
        _lock.release()
        store.log("sync", reason, 0, ok_all, f"{ms}ms {note}"[:400])
        _log.info("sync %s ok=%s %dms %s", reason, ok_all, ms, note)
    return {"ok": ok_all, "note": note, "ms": ms, "atText": _fmt(_state["at"])}


def _sync_att_bad() -> str:
    """把飞书「考勤异常」整表镜像到本地 att_bad，分析页只读本地库。"""
    from app import routes
    from app.connectors import lark
    rows, note, _src = lark._rows_with_id(lark.T_ATT_BAD, True)
    if not rows:
        return f"考勤异常跳过（{note or '未读到'}）"
    out = []
    for r in rows:
        d = lark._d10(r.get("考勤日期"))
        if not d:
            continue
        out.append({
            "rid": r.get("_id") or "",
            "date": d,
            "className": routes._norm_class(lark._text(r.get("班级"))),
            "studentNo": lark._text(r.get("学号")),
            "name": lark._text(r.get("姓名")),
            "status": (lark._text(r.get("考勤状态")) or "").strip(),
            "payload": {k: lark._text(v) for k, v in r.items()},
        })
    n = store.replace_att_bad(out)
    return f"考勤异常 {n} 条"


def _sync_contacts() -> str:
    """学生表里若有「邮箱 / QQ邮箱 / Mail」列，自动同步到本地 student_contact。

    没这一列就什么都不做，返回提示；老师加列后下一轮同步即生效，不用改代码。
    """
    from app.connectors import lark
    rec, note, _src = lark.cached_records(lark.T_STU, False)
    if not rec:
        return "学生邮箱跳过（学生表未读到）"
    rows = lark.row_to_dict(rec)
    if not rows:
        return "学生邮箱跳过（学生表为空）"
    heads = list(rows[0].keys())
    mail_key = next((h for h in heads if any(t in str(h).lower() for t in ("邮箱", "qq", "mail"))), "")
    if not mail_key:
        return "学生邮箱跳过（学生表暂无邮箱列）"
    out = []
    for r in rows:
        sid = lark._text(r.get("学号")).strip()
        mail = lark._text(r.get(mail_key)).strip()
        if sid and "@" in mail:
            out.append({"sid": sid, "name": lark._text(r.get("学生姓名")).strip(), "email": mail})
    n = store.upsert_contacts(out, source="feishu")
    return f"学生邮箱 {n} 条（列：{mail_key}）"


def kick(reason: str = "write") -> None:
    """写飞书之后异步补一次同步，避免页面读到刚写之前的镜像。"""
    def _run():
        sync_all(reason=reason)
    threading.Thread(target=_run, name=f"sync-{reason}", daemon=True).start()


def _token_alive() -> tuple[bool, str]:
    """本地判断飞书令牌还活着没：过期就不去白连飞书（免得无谓请求）。"""
    try:
        from app.connectors import lark
        age, _tok = lark.credential_age()
        if age < 0 or age > 45:
            return False, f"飞书令牌已过期（{age} 分钟前注入），请在豆包会话里说一句「同步数据」"
        return True, ""
    except Exception as e:  # noqa: BLE001
        _log.warning("token check failed: %s", e)
        return True, ""


def sync_attendance(reason: str = "att") -> dict:
    """只同步考勤两块（场次 + 异常表），用于 20:00 的考勤定点同步。"""
    if not _lock.acquire(blocking=False):
        return {"ok": False, "skipped": True, "note": "同步进行中，稍后再试"}
    t0 = time.time()
    _state.update(running=True, source=reason)
    lines: list[str] = []
    ok_all = True
    try:
        from app import routes
        from app.connectors import lark
        try:
            items, note_s, _src = lark.attendance_sessions(True)
            if items:
                store.upsert_sessions(items, source="sync")
                lines.append(f"考勤场次 {len(items)} 场")
            else:
                ok_all = False
                lines.append(f"考勤场次失败：{note_s}")
        except Exception as e:
            ok_all = False
            lines.append(f"考勤场次失败：{str(e)[:80]}")
        try:
            lines.append(_sync_att_bad())
        except Exception as e:
            ok_all = False
            lines.append(f"考勤异常失败：{str(e)[:60]}")
    finally:
        ms = int((time.time() - t0) * 1000)
        note = " | ".join(lines)[:300]
        _state.update(at=time.time(), ok=ok_all, note=note, ms=ms, running=False)
        _lock.release()
        store.log("sync", reason, 0, ok_all, f"{ms}ms {note}"[:400])
        _log.info("sync %s ok=%s %dms %s", reason, ok_all, ms, note)
    return {"ok": ok_all, "note": note, "ms": ms, "atText": _fmt(_state["at"])}


def _slot_due(at_text: str, mode: str, now: datetime | None = None) -> bool:
    """到点了、且今天这个档还没跑过（看 sync_log，重启也不会重跑）。"""
    now = now or datetime.now()
    try:
        hh, mm = [int(x) for x in at_text.split(":")[:2]]
    except Exception:  # noqa: BLE001
        return False
    target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if now < target:
        return False
    return store.count_log_since("sync", mode, target.timestamp()) == 0


def tick() -> None:
    """由常驻调度器每 20s 调用一次，全部只读本地判断：

    - 20:00 考勤定点同步（ATT_AT，只同步场次+异常表）；
    - 22:00 全量定点同步（DAILY_AT，考勤+实操+综合+课堂表现）；
    - WORKBENCH_SYNC_INTERVAL>0 时额外按间隔同步（默认 0 = 关）。
    令牌过期只记一条日志，不做重试轰炸。
    """
    if _state["running"]:
        return
    if ATT_AT_ON and _slot_due(ATT_AT, "att"):
        _run_slot("att", ATT_AT, lambda: sync_attendance(reason="att"))
        return
    if DAILY_ON and _slot_due(DAILY_AT, "daily"):
        _run_slot("daily", DAILY_AT, lambda: sync_all(reason="daily", min_gap=0))
        return
    if INTERVAL <= 0:
        return
    if _state["at"] and time.time() - _state["at"] < INTERVAL:
        return
    sync_all(reason="auto", min_gap=MIN_GAP)


def _run_slot(mode: str, at_text: str, fn) -> None:
    good, why = _token_alive()
    if not good:
        store.log("sync", mode, 0, False, f"跳过（{at_text} 档）：{why}"[:400])
        _log.warning("%s slot skipped: %s", mode, why)
        return
    res = fn()
    if res.get("skipped"):
        _log.info("%s slot skipped: %s（下个 tick 再试）", mode, res.get("note"))
