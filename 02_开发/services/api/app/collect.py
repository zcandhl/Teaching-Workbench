# -*- coding: utf-8 -*-
"""采集逻辑：读学习通 -> 写本地库 + 立刻写飞书考勤表。

学习通只在一个地方被读：采集（调度器/命令行）。页面只读飞书与本地库，
不会因为有人刷页面而去请求学习通。
"""

from __future__ import annotations

import time
from datetime import datetime

from app import current_classes, store
from app.connectors import chaoxing, lark
from app.domain import (build_report_phrase, normalize_records, records_from_attend,
                        summarize)
from app.routes import _lessons_from_chaoxing, _real_sessions


def run_lessons() -> tuple[bool, str]:
    rows, note = chaoxing.fetch_lessons()
    if not rows:
        return False, f"课表读取失败：{note}"
    result = _lessons_from_chaoxing(rows, note)
    day = datetime.now().strftime("%Y-%m-%d")
    n = store.upsert_lessons(day, result["items"], source="scheduler")
    lines = [f"{it['start']}-{it['end']} {it['className']} {it['period']} {it['room']}"
             for it in result["items"]]
    return True, f"{day} 写入 {n} 节" + ("：" + " | ".join(lines) if lines else "（今天没课）")


def run_sessions() -> tuple[bool, str, list[dict]]:
    items, note = _real_sessions()
    if not items:
        return False, f"场次：{note}", []
    n = store.upsert_sessions(items, source="scheduler")
    return True, f"写入 {n} 场（{note}）", items


def run_attendance(sessions: list[dict] | None = None) -> tuple[bool, list[str]]:
    if sessions is None:
        _, _, sessions = run_sessions()
    cfg = {c["classId"]: c for c in current_classes.classes()}
    from app.attendance_sync import _feishu_class   # 统一班名：25级计应01班 → 计应25级01班
    today = datetime.now().strftime("%m-%d")
    day_full = datetime.now().strftime("%Y-%m-%d")
    lines: list[str] = []
    for s in sessions:
        # 采集时点正好是下课时刻，此时场次已被判为 done；只认 running 会永远抓不到，
        # 所以今天已下课的场次也要采（date 已是今天，done 相当于“课已上完”）。
        if s.get("date") != today or s.get("state") not in ("running", "done"):
            continue
        c = cfg.get(str(s.get("classId")))
        if not c:
            continue
        fname = _feishu_class(c["className"])        # 场次主键、异常表班级、一句话都用飞书班名
        data, note = chaoxing.fetch_attend_list(s["id"], c["classId"], c["courseId"], c["fid"])
        if data is None:
            lines.append(f"{fname} {s.get('session')} 读取失败：{note}")
            continue
        records = normalize_records(records_from_attend(data), fname, lark.roster())
        summary = summarize(records)
        phrase = build_report_phrase(records, fname, s.get("session") or "本节课", c["course"])
        store.upsert_attendance(s["id"], records, summary, phrase,
                                note=f"平台签到率 {data.get('signRate')}%", source="scheduler")
        # 顺手把本场应到/实到/异常/出勤率回写本地场次行，列表与分析不必等 22:00 同步
        try:
            store.patch_session_counts(s["id"], int(summary.get("expected") or len(records)),
                                       int(summary.get("present") or 0),
                                       int(summary.get("abnormal") or 0),
                                       summary.get("rate"))
        except Exception as e:  # noqa: BLE001
            lines.append(f"{fname} {s.get('session')} 汇总回写本地失败：{str(e)[:40]}")

        # 读到的同时立刻写飞书（场次表 upsert + 异常表增删改），不再等 22:00 对账
        pushed, pnote = False, ""
        for attempt in range(3):      # 飞书偶发 invalid_response：同一套幂等写入重试，最多 3 次
            pushed, pnote = lark.push_attendance(day_full, fname, records,
                                                 summary["expected"], summary["present"],
                                                 summary["abnormal"],
                                                 session=s.get("session") or "",
                                                 course=c.get("course") or "")
            if pushed:
                break
            if attempt < 2:
                time.sleep(12)
        lines.append(f"{fname} {s.get('session')} {len(records)} 人：{phrase}"
                     + ("；已同步飞书" if pushed else f"；飞书同步失败（{pnote}）"))
        # 公假单独留痕到「公假登记表」，不影响出勤率与得分
        if pushed:
            gj_ok, gj_note = lark.push_gongjia(day_full, fname, records,
                                              session=s.get("session") or "",
                                              course=c.get("course") or "")
            if not gj_ok:
                lines.append(f"{fname} {s.get('session')} 公假登记失败：{gj_note}")
    if not lines:
        lines.append("今天没有进行中的场次")
    else:
        from app import attendance_sync   # 兜底自检：公假不进异常表，逐场人数对齐
        iok, imsg = attendance_sync.integrity()
        lines.append(("自检通过：" if iok else "自检异常：") + imsg)
    return bool(lines), lines


def run(command: str = "full") -> tuple[bool, list[str]]:
    out: list[str] = []
    ok = True
    if command == "verify":
        from app import attendance_sync
        good, lines = attendance_sync.sync(days=3)
        return good, ["考勤校验：" + (lines[0] if lines else ""), *lines[1:]]
    if command in ("sign", "sign_dry"):
        from app import sign
        good, lines = sign.create_for_now(dry=(command == "sign_dry"))
        return good, lines
    if command in ("lessons", "full"):
        good, msg = run_lessons()
        ok = ok and good
        out.append(msg)
    sessions: list[dict] = []
    if command in ("sessions", "full", "attendance"):
        good, msg, sessions = run_sessions()
        ok = ok and (good or command != "sessions")
        out.append(msg)
    if command in ("attendance", "full"):
        good, lines = run_attendance(sessions)
        ok = ok and good
        out.extend(lines)
    if command in ("scores", "full"):
        good, msg = run_scores()
        ok = ok and good
        out.append(msg)
    return ok, out


def run_scores() -> tuple[bool, str]:
    """从飞书刷新一次实操成绩并落库（force=true，忽略本地库时效）。"""
    from app.routes import scores as _scores
    try:
        d = _scores(cls="计网25级01班", force=True)
        classes = len(d.get("classes") or [])
        return True, f"成绩：{len(d.get('rows') or [])} 人 · {len(d.get('tasks') or [])} 项 · {classes} 个班"
    except Exception as e:
        return False, f"成绩刷新失败：{e}"

