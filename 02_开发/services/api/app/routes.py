# -*- coding: utf-8 -*-
"""所有对外接口。P3 只做读；写操作在 P4 加确认与审计。"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Body, Header, HTTPException
from pydantic import BaseModel

from app import agent, mock, store
from app import courses as course_registry
from app.connectors import chaoxing, lark, registry, xyb
from app.domain import (band_of, build_report_phrase, check_comment, level_of,
                        records_from_attend, summarize, TAIL)
from app import current_classes
from app.config import FALLBACK_CLASSES, INGEST_TOKEN, PERIODS, SIGN_LEAD_MINUTES

router = APIRouter(prefix="/api/v1")
LESSON_TTL = 300  # 课表缓存 5 分钟，避免每次刷新都打学习通
SCORE_TTL = 900   # 成绩本地库有效期 15 分钟，到期才回源飞书


@router.get("/health")
def health(refresh: bool = False):
    return {"items": registry.snapshot(refresh), "serverTime": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}


@router.get("/meta")
def meta():
    """日期与教学周按系统时间实时推算（学期起始见 config.TERM_START）。"""
    from datetime import date

    from app.config import TERM_START

    today = date.today()
    week = 1
    try:
        term_start = date.fromisoformat(TERM_START)
        week = max(1, (today - term_start).days // 7 + 1)
    except ValueError:
        pass
    wd = "一二三四五六日"[today.weekday()]
    return {
        "dateText": f"{today.year} 年 {today.month} 月 {today.day} 日 · 星期{wd}",
        "week": f"第 {week} 教学周",
        "subtitle": mock.META.get("subtitle", ""),
    }


def _fmt(ts: float | None) -> str:
    return datetime.fromtimestamp(ts).strftime("%m-%d %H:%M") if ts else "--"


def _now_str() -> str:
    return datetime.now().strftime("%m-%d %H:%M:%S")


# ---------------------------------------------------------------- 课程注册表
class CourseIn(BaseModel):
    id: str
    name: str = ""
    term_id: str = ""
    term_name: str = ""
    base_token: str = ""
    tables: dict = {}
    classes: list[str] = []
    enabled: bool = True
    sort: int = 0


@router.get("/courses")
def courses_list():
    """课程列表：前端顶栏下拉与课程管理弹窗都读这里。"""
    return {
        "items": course_registry.all(),
        "current": course_registry.current_id(),
        "default": course_registry.DEFAULT_ID,
    }


@router.post("/courses")
def courses_save(body: CourseIn):
    cid = body.id.strip()
    if not cid:
        raise HTTPException(400, "课程 id 不能为空")
    item = body.model_dump()
    item["id"] = cid
    saved = store.course_save(item)
    course_registry.clear_cache()
    return {"ok": True, "course": saved}


@router.delete("/courses/{cid}")
def courses_delete(cid: str):
    if cid == course_registry.DEFAULT_ID:
        raise HTTPException(400, "默认课程不能删除，可改为停用")
    ok = store.course_delete(cid)
    course_registry.clear_cache()
    return {"ok": ok}


@router.get("/lessons")
def lessons(date: str = "", force: bool = False):
    """课表：优先读本地库（采集脚本写），库里没有再去学习通实时取并落库。"""
    day = date or datetime.now().strftime("%Y-%m-%d")
    if not force:
        items, updated = store.lessons(day, LESSON_TTL)
        if items:
            for it in items:
                it["className"] = _norm_class(it.get("className") or "")
            return {"source": "db", "note": f"本地库 · {len(items)} 节课",
                    "updatedAt": _fmt(updated), "items": items}

    rows, note = chaoxing.fetch_lessons()
    if rows:
        result = _lessons_from_chaoxing(rows, note)
        if result["items"]:
            store.upsert_lessons(datetime.now().strftime("%Y-%m-%d"), result["items"], source="chaoxing")
        return result

    items, updated = store.lessons(day)
    if items:
        for it in items:
            it["className"] = _norm_class(it.get("className") or "")
        return {"source": "db", "note": f"实时读取失败（{note}），显示本地库版本",
                "updatedAt": _fmt(updated), "items": items}

    return {"source": "fallback", "note": f"实时读取失败（{note}），使用兜底数据",
            "updatedAt": datetime.now().strftime("%m-%d %H:%M"), "items": mock.LESSONS}


def _period_span(begin: int, length: int) -> tuple[str, str, str]:
    """第几节 + 连堂数 → (开始, 结束, 节次描述)。"""
    end_no = begin + max(length or 1, 1) - 1
    start = PERIODS.get(begin, ("--:--", "--:--"))[0]
    end = PERIODS.get(end_no, ("--:--", "--:--"))[1]
    label = f"第 {begin} 节" if end_no == begin else f"{begin}-{end_no} 节"
    return start, end, f"{label} · {(end_no - begin + 1) * 45} 分钟"


def _state_of(start: str, end: str, now: datetime) -> tuple[str, str]:
    try:
        s = now.replace(hour=int(start[:2]), minute=int(start[3:]), second=0, microsecond=0)
        e = now.replace(hour=int(end[:2]), minute=int(end[3:]), second=0, microsecond=0)
    except ValueError:
        return "idle", ""
    if now < s:
        return "idle", f"{start} 上课 · 签到 {(s - timedelta(minutes=SIGN_LEAD_MINUTES)).strftime('%H:%M')} 开启"
    if now <= e:
        return "running", "进行中"
    return "done", "已结束"


def _lessons_from_chaoxing(rows: list[dict], note: str) -> dict:
    """只取今天，按节次排序，并把"第几节"换成具体时间。

    学习通把连堂拆成多条（第 3 节、第 4 节各一条），这里按
    同班 + 节次连续 + 同教室合并成一条"3-4 节"。
    """
    today = datetime.now().strftime("%m-%d")
    cfg = {c["classId"]: c for c in current_classes.classes()}

    rows_today = sorted(
        [r for r in rows if r.get("day") == today],
        key=lambda r: (r["classId"], int(r.get("beginNumber") or 0)),
    )

    merged: list[dict] = []
    for r in rows_today:
        begin = int(r.get("beginNumber") or 1)
        last = merged[-1] if merged else None
        if (last and last["classId"] == r["classId"] and last["room"] == (r.get("room") or "—")
                and last["beginNumber"] + last["length"] == begin):
            last["length"] += 1
            continue
        merged.append({
            "classId": r["classId"],
            "className": r.get("className") or "",
            "courseId": r.get("courseId"),
            "fid": r.get("fid"),
            "room": r.get("room") or "—",
            "courseName": r.get("courseName") or "",
            "beginNumber": begin,
            "length": 1,
        })

    items = []
    for m in merged:
        base = cfg.get(m["classId"], {})
        start, end, period = _period_span(m["beginNumber"], m["length"])
        state, extra = _state_of(start, end, datetime.now())
        sign_start = (datetime.combine(datetime.today(), datetime.strptime(start, "%H:%M").time())
                      - timedelta(minutes=SIGN_LEAD_MINUTES)).strftime("%H:%M")
        items.append({
            "id": f"CX-{m['classId']}-{m['beginNumber']}",
            "start": start,
            "end": end,
            "period": period,
            "className": _norm_class(base.get("className") or m["className"] or ""),
            "course": m.get("courseName") or base.get("course") or "路由交换技术",
            "room": m["room"],
            "expected": base.get("students", 0),
            "present": 0,
            "state": state,
            "signStart": sign_start,
            "note": extra,
            "classId": m["classId"],
            "courseId": m["courseId"],
            "fid": m["fid"],
        })
    items.sort(key=lambda x: x["start"])
    if not items:
        return {"source": "chaoxing", "note": f"{note}（今天课表为空）",
                "updatedAt": datetime.now().strftime("%m-%d %H:%M"), "items": []}
    return {"source": "chaoxing", "note": note, "updatedAt": datetime.now().strftime("%m-%d %H:%M"),
            "items": items}


def _clean_sessions(items: list[dict], limit: int = 500) -> list[dict]:
    """统一班名 + 去重：同一「班级×日期×节次」只留一条，优先飞书记录 id（rec 开头）。

    现场次表与学习通探测会各写一份同一节课，班名写法也不同（计网25级60班 / 25级计网60班），
    不归一会导致左侧场次列表按班名精确匹配时为空。
    """
    picked: dict[tuple, dict] = {}
    for it in items:
        it["className"] = _norm_class(it.get("className") or "")
        key = (it.get("date") or "", it["className"], it.get("session") or "")
        cur = picked.get(key)
        if cur is None or (str(it.get("id")).startswith("rec") and not str(cur.get("id")).startswith("rec")):
            picked[key] = it
    out = sorted(picked.values(), key=lambda x: (x.get("date") or "", x.get("beginNumber") or 0), reverse=True)
    # 同一班同一天若已有带节次的记录，丢掉节次为空的那条（学习通探索留下的残行）
    filled = {(x.get("date"), x["className"]) for x in out if x.get("session")}
    out = [x for x in out if x.get("session") or (x.get("date"), x["className"]) not in filled]
    # 连排课（1-8）与按大节拆开的 1-2/3-4/5-6/7-8 会同时存在：
    # 口径是"长连排按大节各签一次"，所以以大节为准，把被大节完全覆盖的整段记录丢掉，
    # 否则同一班同一天会冒出 5 条同名场次，看着像「两个计网02班」。
    by_day: dict[tuple, list[dict]] = {}
    for x in out:
        by_day.setdefault((x.get("date") or "", x["className"]), []).append(x)
    covered: set = set()
    for key, group in by_day.items():
        spans = [(x, _span_of(x.get("session") or "")) for x in group]
        for xi, si in spans:
            if not si:
                continue
            others = [sj for xj, sj in spans if xj is not xi and sj]
            parts: set[int] = set()
            for b, e in others:
                if (e - b) < (si[1] - si[0]):      # 只用更窄的段来判"是否被拆节覆盖"
                    parts.update(range(b, e + 1))
            if all(p in parts for p in range(si[0], si[1] + 1)):
                covered.add(id(xi))
    out = [x for x in out if id(x) not in covered]
    return out[:limit]


def _filter_course(items: list[dict], course_name: str = "") -> list[dict]:
    """只留当前课程的场次。

    同一班名在不同课程里各有一份课（如计网02班的平日课与专周实训），
    混在一起就会看到「两个计网02班」。课程名取场次 payload 里的 courseName，
    与课程注册表 name 精确比对；没有课程名的老记录保留，避免误删。
    """
    if not course_name:
        return items
    return [x for x in items if not x.get("course") or x.get("course") == course_name]


def _current_course_name() -> str:
    try:
        return str(course_registry.current().get("name") or "")
    except Exception:
        return ""


def _span_of(session: str) -> tuple[int, int] | None:
    """「1-8节」→(1,8)；「5-6节」→(5,6)；解析不了返回 None。"""
    import re
    m = re.match(r"^(\d+)\s*-\s*(\d+)\s*节", (session or "").strip())
    return (int(m.group(1)), int(m.group(2))) if m else None


@router.get("/hours")
def hours(month: str = ""):
    """课时核算：按全学期场次（本地库全量、已去重）折算，支持任意月份。

    口径：1 个签到大节 = 2 课时；课时 = 大节数 × 2 × 人数系数（在册人数分档）。
    与页面不再依赖「当前加载的 20 条场次」，所以统计和实际采集量一致。
    """
    from app.config import TERM_START
    from app.domain import band_of as _band  # 前端同一套分档，避免两处口径漂移

    items, updated = store.sessions(1000)
    items = _filter_course(_clean_sessions(items, limit=1000), _current_course_name())
    sizes = store.class_sizes()
    term = datetime.fromisoformat(TERM_START).date()
    today = datetime.now().date()

    def full_date(d: str) -> str:
        if len(d) >= 10:
            return d[:10]
        mm = int(d[:2])
        year = term.year if mm >= term.month else term.year + 1
        return f"{year}-{d}"

    months: list[str] = []
    y, m = term.year, term.month
    while (y, m) <= (today.year, today.month):
        months.append(f"{y}-{m:02d}")
        m += 1
        if m > 12:
            y, m = y + 1, 1

    rows: dict[str, dict] = {}
    for it in items:
        cls = it.get("className") or ""
        if not cls:
            continue
        d = full_date(it.get("date") or "")
        key = (d, cls, it.get("session") or "")
        r = rows.setdefault(cls, {"className": cls, "course": it.get("course") or "—",
                                  "students": sizes.get(cls) or it.get("expected") or 0,
                                  "seen": set(), "dates": [], "iso": {},
                                  "months": {}})
        if key in r["seen"]:
            continue
        r["seen"].add(key)
        r["dates"].append(d)
        wk = datetime.fromisoformat(d).isocalendar()
        wkkey = f"{wk[0]}-{wk[1]:02d}"
        r["iso"][wkkey] = r["iso"].get(wkkey, 0) + 1
        mk = d[:7]
        node = r["months"].setdefault(mk, {"sessions": 0, "hours": 0.0})
        node["sessions"] += 1

    out = []
    for r in rows.values():
        students = max(int(r["students"] or 0), 1)
        band = _band(students)
        coef = band["coef"]
        big = max(r["iso"].values()) if r["iso"] else 0
        weekly_hours = big * 2
        term_sessions = len(r["dates"])
        for mk, node in r["months"].items():
            node["hours"] = round(node["sessions"] * 2 * coef, 2)
        out.append({
            "className": r["className"], "course": r["course"], "students": students,
            "band": {"label": band["label"], "coef": coef},
            "weeklyBig": big, "weeklyHours": weekly_hours,
            "termSessions": term_sessions, "termHours": round(term_sessions * 2 * coef, 2),
            "theoryHours": round(weekly_hours * 13 * coef, 2),
            "months": r["months"],
            "firstDate": min(r["dates"]) if r["dates"] else "",
            "lastDate": max(r["dates"]) if r["dates"] else "",
        })
    out.sort(key=lambda x: x["termHours"], reverse=True)

    # 月份汇总：只保留有场次的月份（加上本月，便于看出"本月为 0"）
    month_totals = []
    for mk in months:
        ss = sum(x["months"].get(mk, {}).get("sessions", 0) for x in out)
        if ss == 0 and mk != months[-1]:
            continue
        month_totals.append({
            "k": mk, "label": f"{int(mk[5:])} 月", "sessions": ss,
            "hours": round(sum(x["months"].get(mk, {}).get("hours", 0) for x in out), 2),
        })

    return {"ok": True, "source": "db", "updatedAt": _fmt(updated),
            "termStart": term.strftime("%Y-%m-%d"),
            "month": month, "months": month_totals,
            "rows": out,
            "totals": {"classes": len(out), "sessions": sum(x["termSessions"] for x in out),
                       "hours": round(sum(x["termHours"] for x in out), 2),
                       "theory": round(sum(x["theoryHours"] for x in out), 2),
                       "students": sum(x["students"] for x in out)}}


@router.get("/attendance/sessions")
def sessions(force: bool = False, limit: int = 500):
    """签到场次：默认读本地库（后台同步写入），force=true 才回源飞书场次表。"""
    course = _current_course_name()
    if not force:
        items, updated = store.sessions(max(limit, 200))
        items = _filter_course(_clean_sessions(items, limit=limit), course)
        if items:
            return {"source": "db", "note": f"本地库 · 近 {len(items)} 场",
                    "updatedAt": _fmt(updated), "items": items}
    if force:
        blocked, why = lark.read_blocked()
        if not blocked:
            blocked, why = lark.live_recently()
        if blocked:
            items, updated = store.sessions(max(limit, 200))
            items = _filter_course(_clean_sessions(items, limit=limit), course)
            if items:
                return {"source": "db", "note": f"{why}，显示本地库版本",
                        "updatedAt": _fmt(updated), "items": items}
    items, note, _src = lark.attendance_sessions(force)
    if items:
        store.upsert_sessions(items, source="lark")
        return {"source": "lark", "note": f"飞书场次表 · 近 {len(items)} 场 · {note}",
                "updatedAt": datetime.now().strftime("%m-%d %H:%M"),
                "items": _filter_course(_clean_sessions(items), course)}

    items, updated = store.sessions(max(limit, 200))
    items = _filter_course(_clean_sessions(items, limit=limit), course)
    if items:
        return {"source": "db", "note": f"飞书读取失败（{note}），显示本地库版本",
                "updatedAt": _fmt(updated), "items": items}

    return {"source": "fallback", "note": f"飞书读取失败（{note}），使用兜底数据",
            "updatedAt": datetime.now().strftime("%m-%d %H:%M"), "items": mock.SESSIONS}


def _real_sessions() -> tuple[list[dict], str]:
    """扫三个班近 10 天的签到活动，同时把 activeId→班级坐标 存起来给明细用。"""
    lessons, _ = chaoxing.fetch_lessons()
    # 同一天同一班的连堂在接口里是拆开的，先合并成一段再算上课时间
    cells: dict[tuple[str, str], dict] = {}
    for r in lessons or []:
        key = (r.get("day") or "", r.get("classId") or "")
        b = int(r.get("beginNumber") or 0)
        l = max(int(r.get("length") or 1), 1)
        if not b:
            continue
        cur = cells.get(key)
        if cur:
            cur["beginNumber"] = min(cur["beginNumber"], b)
            cur["lastNumber"] = max(cur["lastNumber"], b + l - 1)
        else:
            cells[key] = {"beginNumber": b, "lastNumber": b + l - 1}
    by_cell: dict[tuple[str, str], dict] = {}
    for key, c in cells.items():
        try:
            start, end, _ = _period_span(c["beginNumber"], c["lastNumber"] - c["beginNumber"] + 1)
        except ValueError:
            continue
        by_cell[key] = {"start": start, "end": end,
                        "beginNumber": c["beginNumber"],
                        "length": c["lastNumber"] - c["beginNumber"] + 1}

    today = datetime.now().date()
    items: list[dict] = []
    act_map: dict[str, dict] = {}

    for c in current_classes.classes():
        acts, note = chaoxing.fetch_activities(c["courseId"], c["classId"], c["fid"])
        if not acts:
            continue
        for a in acts:
            if a.get("activeType") != 2:
                continue
            ts = a.get("createtime") or 0
            if not ts:
                continue
            dt = datetime.fromtimestamp(ts / 1000)
            if (today - dt.date()).days > 10:
                continue

            day = dt.strftime("%m-%d")
            hhmm = dt.strftime("%H:%M")
            lesson = by_cell.get((day, c["classId"]))
            period = _period_of(lesson, hhmm) if lesson else ""
            aid = str(a.get("activeId"))
            same_day = dt.date() == today
            ended = same_day and lesson and _now_hhmm() > (lesson.get("end") or "23:59")

            items.append({
                "id": aid,
                "label": f"{day} · {hhmm} · {c['className']}",
                "sub": f"{a.get('typeTitle') or '签到'} · 点击查看名单",
                "state": "done" if (not same_day or ended) else "running",
                "className": c["className"],
                "classId": c["classId"],
                "session": period,
                "beginNumber": int((lesson or {}).get("beginNumber") or 0),
                "course": c["course"],
                "date": day,
                "time": hhmm,
            })
            act_map[aid] = {**c, "session": period, "day": day, "hhmm": hhmm}

    store.put("act_map", act_map)
    items.sort(key=lambda x: (x["date"], x["time"]), reverse=True)
    note = f"近 10 天 {len(items)} 场签到" if items else "近期没有签到活动"
    return items[:20], note


def _now_hhmm() -> str:
    return datetime.now().strftime("%H:%M")


def _period_of(lesson: dict, hhmm: str) -> str:
    """签到活动多半在上课后一两分钟发起，所以允许提前 45 分钟到课后 15 分钟的误差。"""
    start, end = lesson.get("start"), lesson.get("end")
    if not start or not end:
        return ""
    if _shift(start, -45) <= hhmm <= _shift(end, 15):
        begin = int(lesson.get("beginNumber") or 0)
        span = int(lesson.get("length") or 1)
        if not begin:
            return ""
        if span > 2:          # 1-8 节整天连排：按签到发起时刻落到具体大节，避免场次主键全撞成"1-8节"
            from app.config import PERIODS
            last = begin + span - 1
            hit = None
            for sec in range(begin, last + 1):
                p = PERIODS.get(sec)
                if not p:
                    continue
                if _shift(p[0], -25) <= hhmm <= p[1]:
                    hit = sec
                    break
            if hit is None:   # 落在课间/午休等空档时，归到最近的大节，别再退回整天 1-8
                for sec in range(last, begin - 1, -1):
                    p = PERIODS.get(sec)
                    if p and hhmm >= p[1]:
                        hit = sec
                        break
            if hit is None:
                hit = begin
            pair = hit if hit % 2 else hit - 1
            if pair < begin:
                pair = begin
            if pair + 1 <= last:
                return f"{pair}-{pair + 1}节"
            return f"{pair}节"
        return f"{begin}-{begin + span - 1}节" if span > 1 else f"{begin}节"
    return ""


def _shift(hhmm: str, minutes: int) -> str:
    t = datetime.strptime(hhmm, "%H:%M") + timedelta(minutes=minutes)
    return t.strftime("%H:%M")


def _d10_or_year(x: dict) -> str:
    """场次日期补全年份：优先 dateFull，否则 MM-DD 按学期推（9-12 月当年，1-7 月次年）。"""
    if x.get("dateFull"):
        return str(x["dateFull"])
    d = x.get("date") or ""
    if len(d) < 5:
        return ""
    try:
        m = int(d[:2])
    except ValueError:
        return ""
    from app.config import TERM_START
    start_year = int(str(TERM_START)[:4])
    y = start_year if m >= 8 else start_year + 1
    return f"{y}-{d}"


def _local_attendance(cls: str = "", days: int = 30) -> dict:
    """本地库版的考勤分析：场次读 session 表，异常读 att_bad 镜像，全程不碰飞书。"""
    raw, _upd = store.sessions(500)
    items = _clean_sessions(raw, limit=500)
    if not items:
        return {"ok": False, "error": "本地库暂无场次，先点顶栏「同步数据」"}
    days = max(1, min(int(days or 30), 120))
    cutoff = (datetime.now().date() - timedelta(days=days)).isoformat()
    items = [{**x, "dateFull": _d10_or_year(x)} for x in items]
    # 一门课一个 base：分析只能算本课场次，否则平日课与专周课会混在一起（同班名会被重复计入）
    items = _filter_course(items, _current_course_name())
    inrange = [x for x in items if (x.get("dateFull") or "") >= cutoff]
    want = _norm_class(cls) if cls else ""
    scoped = [x for x in inrange if not want or _norm_class(x.get("className") or "") == want]

    exp = sum(int(x.get("expected") or 0) for x in scoped)
    pre = sum(int(x.get("present") or 0) for x in scoped)
    abn = sum(int(x.get("abnormal") or 0) for x in scoped)
    rate = round(pre / exp * 100, 1) if exp else 0.0

    groups: dict[str, dict] = {}
    for x in inrange:
        c = _norm_class(x.get("className") or "")
        g = groups.setdefault(c, {"cls": c, "sessions": 0, "expected": 0, "present": 0, "abnormal": 0})
        g["sessions"] += 1
        g["expected"] += int(x.get("expected") or 0)
        g["present"] += int(x.get("present") or 0)
        g["abnormal"] += int(x.get("abnormal") or 0)
    by_class = []
    for g in groups.values():
        g["rate"] = round(g["present"] / g["expected"] * 100, 1) if g["expected"] else 0.0
        by_class.append(g)
    by_class.sort(key=lambda x: x["rate"], reverse=True)

    trend = [{"label": x.get("label") or "", "date": x.get("dateFull") or "",
              "session": x.get("session") or "", "className": x.get("className") or "",
              "expected": int(x.get("expected") or 0), "present": int(x.get("present") or 0),
              "abnormal": int(x.get("abnormal") or 0), "rate": float(x.get("rate") or 0)} for x in scoped][:24]
    trend.sort(key=lambda x: (x["date"], x["session"]))

    bad = store.read_att_bad(days, want)
    # 异常表没有课程字段，用「日期+班级+节次」对齐本课场次，避免别的课的异常混进来
    allowed = {(x.get("dateFull", "")[5:], _norm_class(x.get("className") or ""),
                (x.get("session") or "").strip()) for x in scoped}
    bad = [r for r in bad
           if ((r.get("date") or "")[5:], _norm_class(r.get("className") or ""),
               str((r.get("payload") or {}).get("节次") or "").strip()) in allowed]
    types = {"absent": 0, "leave": 0, "late": 0}
    stu: dict[str, dict] = {}
    for r in bad:
        st = (r.get("status") or "").strip()
        cat = lark.STATE_MAP.get(st, "absent")
        key = "leave" if cat == "leave" else "late" if cat == "late" else "absent"
        types[key] += 1
        sid = r.get("studentNo") or ""
        if not sid:
            continue
        s = stu.setdefault(sid, {"id": sid, "name": r.get("name") or "",
                                 "className": r.get("className") or "", "count": 0, "types": {}, "last": ""})
        s["count"] += 1
        s["types"][st or "未签到"] = s["types"].get(st or "未签到", 0) + 1
        s["last"] = max(s["last"], r.get("date") or "")
    students = sorted(stu.values(), key=lambda x: (-x["count"], x["id"]))[:10]
    return {"ok": True, "source": "db",
            "range": {"days": days, "from": cutoff, "to": datetime.now().date().isoformat(),
                      "cls": cls or "全部班级", "sessions": len(scoped)},
            "kpi": {"sessions": len(scoped), "expected": exp, "present": pre,
                    "abnormal": abn, "rate": rate,
                    "leave": types["leave"], "absent": types["absent"], "late": types["late"]},
            "trend": trend, "byClass": by_class,
            "types": [{"k": "absent", "label": "旷课/未签到", "v": types["absent"]},
                      {"k": "leave", "label": "请假", "v": types["leave"]},
                      {"k": "late", "label": "迟到/早退", "v": types["late"]}],
            "students": students,
            "note": f"本地库 {len(items)} 场（去重）· 异常表 {len(bad)} 条"}


@router.get("/attendance/analysis")
def attendance_analysis(cls: str = "", days: int = 30, force: bool = False):
    """考勤分析：区间内场次趋势、班级对比、异常构成、需关注学生。

    默认只读本地库（场次 + 考勤异常镜像），毫秒级；force=true 才回源飞书。
    """
    if not force:
        local = _local_attendance(cls, days)
        if local.get("ok"):
            return local
    items, note, src = lark.attendance_sessions(force)
    if not items:
        return {"ok": False, "error": f"场次读取失败：{note}",
                "kpi": {}, "trend": [], "byClass": [], "types": [], "students": []}
    days = max(1, min(int(days or 30), 120))
    cutoff = (datetime.now().date() - timedelta(days=days)).isoformat()

    def _same_class(a: str, b: str) -> bool:
        return a == b or routes_norm_class(a) == routes_norm_class(b)

    inrange = [x for x in items if (x.get("dateFull") or "") >= cutoff]
    scoped = [x for x in inrange if not cls or _same_class(x.get("className") or "", cls)]

    exp = sum(int(x.get("expected") or 0) for x in scoped)
    pre = sum(int(x.get("present") or 0) for x in scoped)
    abn = sum(int(x.get("abnormal") or 0) for x in scoped)
    rate = round(pre / exp * 100, 1) if exp else 0.0

    groups: dict[str, dict] = {}
    for x in inrange:
        g = groups.setdefault(x.get("className") or "", {"cls": x.get("className") or "",
                                                          "sessions": 0, "expected": 0,
                                                          "present": 0, "abnormal": 0})
        g["sessions"] += 1
        g["expected"] += int(x.get("expected") or 0)
        g["present"] += int(x.get("present") or 0)
        g["abnormal"] += int(x.get("abnormal") or 0)
    by_class = []
    for g in groups.values():
        g["rate"] = round(g["present"] / g["expected"] * 100, 1) if g["expected"] else 0.0
        by_class.append(g)
    by_class.sort(key=lambda x: x["rate"], reverse=True)

    trend = [{"label": x.get("label") or "", "date": x.get("dateFull") or "",
              "session": x.get("session") or "", "className": x.get("className") or "",
              "expected": int(x.get("expected") or 0), "present": int(x.get("present") or 0),
              "abnormal": int(x.get("abnormal") or 0),
              "rate": float(x.get("rate") or 0)} for x in scoped][:24]
    trend.sort(key=lambda x: (x["date"], x["session"]))

    bad_rows, bnote, _ = lark._rows_with_id(lark.T_ATT_BAD, force)
    types = {"absent": 0, "leave": 0, "late": 0}
    stu: dict[str, dict] = {}
    if bad_rows:
        for r in bad_rows:
            d = lark._d10(r.get("考勤日期"))
            if not d or d < cutoff:
                continue
            c = lark._text(r.get("班级"))
            if cls and not _same_class(c, cls):
                continue
            st = (lark._text(r.get("考勤状态")) or "").strip()
            cat = lark.STATE_MAP.get(st, "absent")
            key = "leave" if cat == "leave" else "late" if cat == "late" else "absent"
            types[key] += 1
            sid = lark._text(r.get("学号"))
            if not sid:
                continue
            s = stu.setdefault(sid, {"id": sid, "name": lark._text(r.get("姓名")),
                                     "className": c, "count": 0, "types": {},
                                     "last": ""})
            s["count"] += 1
            s["types"][st or "未签到"] = s["types"].get(st or "未签到", 0) + 1
            s["last"] = max(s["last"], d)
            if not s["name"]:
                s["name"] = lark._text(r.get("姓名"))
    students = sorted(stu.values(), key=lambda x: (-x["count"], x["last"]))[:10]

    return {"ok": True, "source": src,
            "range": {"days": days, "from": cutoff,
                      "to": datetime.now().date().isoformat(),
                      "cls": cls or "全部班级", "sessions": len(scoped)},
            "kpi": {"sessions": len(scoped), "expected": exp, "present": pre,
                    "abnormal": abn, "rate": rate,
                    "leave": types["leave"], "absent": types["absent"], "late": types["late"]},
            "trend": trend, "byClass": by_class,
            "types": [{"k": "absent", "label": "旷课/未签到", "v": types["absent"]},
                      {"k": "leave", "label": "请假", "v": types["leave"]},
                      {"k": "late", "label": "迟到/早退", "v": types["late"]}],
            "students": students,
            "note": f"飞书场次表 {len(inrange)} 场 · 异常表 {bnote}"}


def routes_norm_class(name: str) -> str:
    """与 _norm_class 同口径，供分析接口复用。"""
    return _norm_class(name)


@router.get("/analysis/overview")
def analysis_overview(cls: str = "", days: int = 30, force: bool = False):
    """数据分析（独立页）：出勤 + 实操/综合成绩，含分项、任务、风险与班级对比。"""
    att = attendance_analysis(cls=cls, days=days, force=force)
    students: list[dict] = []
    note = "本地库"
    src = "db"
    if not force:
        for r in store.all_students():
            students.append({
                "id": r.get("student_no") or "", "name": r.get("name") or "",
                "className": _norm_class(r.get("class_name") or ""),
                "classroom": r.get("classroom"), "attendance": r.get("attendance"),
                "practice": r.get("practice"), "projectDone": r.get("project_done"),
                "total": r.get("total"), "rank": r.get("rank"),
            })
    if not students:
        rec, note, src = lark.cached_records(lark.T_STU, force)
        if not rec:
            return {"ok": False, "error": f"学生表读取失败：{note}", "attendance": att}
        rows = lark.row_to_dict(rec)
        for r in rows:
            cn = _norm_class(lark._text(r.get("班级")))
            if not cn:
                continue
            students.append({
                "id": lark._text(r.get("学号")), "name": lark._text(r.get("学生姓名")),
                "className": cn, "classroom": lark._num(r.get("课堂表现得分")),
                "attendance": lark._num(r.get("出勤得分")), "practice": lark._num(r.get("实操平均分")),
                "projectDone": lark._num(r.get("项目完成度")), "total": lark._num(r.get("总分")),
                "rank": lark._num(r.get("排名")),
            })
    all_cls = sorted({s["className"] for s in students})
    want = _norm_class(cls) if cls else ""
    scoped = [s for s in students if not want or s["className"] == want]

    def avg(vals: list[float]) -> float:
        vals = [v for v in vals if v is not None]
        return round(sum(vals) / len(vals), 2) if vals else 0.0

    def std(vals: list[float]) -> float:
        vals = [v for v in vals if v is not None]
        if len(vals) < 2:
            return 0.0
        m = sum(vals) / len(vals)
        return round((sum((v - m) ** 2 for v in vals) / len(vals)) ** 0.5, 2)

    def median(vals: list[float]) -> float:
        vals = sorted(v for v in vals if v is not None)
        if not vals:
            return 0.0
        n = len(vals)
        return round(vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2, 2)

    totals = [float(s["total"]) for s in scoped if s["total"] is not None]
    passed = sum(1 for t in totals if t >= 60)
    bands = [("<60", 0), ("60-69", 0), ("70-79", 0), ("80-89", 0), ("90+", 0)]
    for t in totals:
        i = 0 if t < 60 else 1 if t < 70 else 2 if t < 80 else 3 if t < 90 else 4
        bands[i] = (bands[i][0], bands[i][1] + 1)
    band_rows = []
    for k, v in bands:
        band_rows.append({"k": k, "v": v,
                          "pct": round(v / len(totals) * 100, 1) if totals else 0.0})

    parts = [
        {"k": "课堂表现", "v": avg([s["classroom"] for s in scoped]), "full": 2},
        {"k": "出勤得分", "v": avg([s["attendance"] for s in scoped]), "full": 100},
        {"k": "实操均分", "v": avg([s["practice"] for s in scoped]), "full": 100},
        {"k": "项目完成", "v": avg([(s["projectDone"] or 0) * 100 for s in scoped]), "full": 100},
    ]

    top = max(totals) if totals else 0
    top_name = next((s["name"] for s in scoped if s["total"] == top), "")
    bot = min(totals) if totals else 0
    bot_name = next((s["name"] for s in scoped if s["total"] == bot), "")

    # 实操任务表现：优先用本地镜像（同步时已落库，毫秒级、不依赖飞书在线）
    scope_cls = sorted({s["className"] for s in scoped})
    tasks = store.task_stats(scope_cls)
    task_note = "" if tasks else "本地库暂无实操矩阵，点顶栏「同步数据」后重试"

    # 学情风险：分数、出勤、项目、考勤异常多维判定
    bad_cnt = {s["id"]: s["count"] for s in (att.get("students") or [])}
    risk = []
    for s in scoped:
        why: list[str] = []
        if s["total"] is not None and s["total"] < 60:
            why.append("综合不及格")
        if s["attendance"] is not None and s["attendance"] < 60:
            why.append("出勤得分偏低")
        if s["practice"] is not None and s["practice"] < 60:
            why.append("实操不及格")
        if s["projectDone"] is not None and s["projectDone"] < 0.15:
            why.append("项目完成严重滞后")
        if bad_cnt.get(s["id"], 0) >= 3:
            why.append(f"考勤异常 {bad_cnt[s['id']]} 次")
        if not why:
            continue
        sev = 2 if ((s["total"] or 100) < 60 or (s["attendance"] or 100) < 50) else 1
        risk.append({"id": s["id"], "name": s["name"], "className": s["className"],
                     "total": s["total"], "practice": s["practice"],
                     "attendance": s["attendance"], "bad": bad_cnt.get(s["id"], 0),
                     "sev": sev, "why": why})
    risk.sort(key=lambda x: (-x["sev"], x["total"] if x["total"] is not None else 999))

    by_class = []
    for cn in all_cls:
        group = [s for s in students if s["className"] == cn]
        ac = next((g for g in att.get("byClass", []) if _norm_class(g["cls"]) == cn), {})
        by_class.append({"cls": cn, "n": len(group), "rate": ac.get("rate", 0),
                         "practice": avg([g["practice"] for g in group]),
                         "total": avg([g["total"] for g in group])})
    by_class.sort(key=lambda x: x["total"], reverse=True)

    compare = None
    if want:
        mine = scoped
        grade = students
        ac_mine = next((g for g in att.get("byClass", []) if _norm_class(g["cls"]) == want), {})
        compare = {
            "cls": want,
            "mine": {"n": len(mine), "rate": ac_mine.get("rate", 0),
                     "practice": avg([s["practice"] for s in mine]),
                     "total": avg([s["total"] for s in mine]),
                     "pass": round(sum(1 for s in mine if (s["total"] or 0) >= 60) / max(1, len(mine)) * 100, 1)},
            "grade": {"n": len(grade), "rate": round(sum(g["rate"] * g["n"] for g in by_class) / max(1, sum(g["n"] for g in by_class)), 1), "practice": avg([s["practice"] for s in grade]),
                      "total": avg([s["total"] for s in grade]),
                      "pass": round(sum(1 for s in grade if (s["total"] or 0) >= 60) / max(1, len(grade)) * 100, 1)},
        }

    low = sorted([s for s in scoped if s["total"] is not None], key=lambda s: s["total"])[:8]
    return {"ok": True, "source": src,
            "range": {"days": days, "cls": want or "全部班级"},
            "attendance": att,
            "scores": {"n": len(scoped), "avgTotal": avg(totals),
                       "avgPractice": avg([s["practice"] for s in scoped]),
                       "avgAttendance": avg([s["attendance"] for s in scoped]),
                       "avgClassroom": avg([s["classroom"] for s in scoped]),
                       "avgProject": avg([s["projectDone"] for s in scoped]),
                       "passRate": round(passed / len(totals) * 100, 1) if totals else 0.0,
                       "max": top, "maxName": top_name, "min": bot, "minName": bot_name,
                       "median": median(totals), "std": std(totals)},
            "bands": band_rows,
            "parts": parts,
            "tasks": tasks, "taskNote": task_note,
            "risk": risk[:20], "riskTotal": len(risk),
            "byClass": by_class, "compare": compare, "low": low,
            "classes": all_cls}

@router.post("/attendance/{session_id}/mark")
def attendance_mark(session_id: str, payload: dict = Body(...)):
    """页面手工改判某个学生考勤状态（备份手段，写回飞书异常表）。

    body: {"id": "学号", "status": "缺勤/事假/病假/公假/迟到/已到课"}
    """
    sid = str(payload.get("id") or "").strip()
    status = str(payload.get("status") or "").strip()
    if not sid or not status:
        return {"ok": False, "error": "缺少学号或状态"}
    rows, note, _ = lark._rows_with_id(lark.T_ATT_SESS, force=False)
    if not rows:
        return {"ok": False, "error": f"场次表读取失败：{note}"}
    target = next((r for r in rows if r.get("_id") == session_id), None)
    if not target:
        return {"ok": False, "error": "场次表里没有这场签到"}
    cls = lark._text(target.get("班级"))
    dfull = lark._d10(target.get("日期"))
    parsed = lark.split_key(lark._text(target.get("场次")))
    session = lark._text(target.get("节次")) or parsed[2] or ""
    name = str(payload.get("name") or "").strip()
    ok, msg = lark.mark_attendance(cls, dfull, session, sid, name, status,
                                   note=str(payload.get("note") or "工作台手改")[:60])
    if not ok:
        return {"ok": False, "error": msg}
    fresh, dnote, _src = lark.attendance_detail(session_id, force=True)
    if not fresh:
        return {"ok": True, "markNote": msg, "warning": f"已写入但重读失败：{dnote}"}
    # 手改后把场次表的应到/实到/异常/出勤率一起校准，避免两表对不上
    sm = fresh.get("summary") or {}
    try:
        patch = {"应到人数": sm.get("expected"), "实到人数": sm.get("present"),
                 "异常人数": int(sm.get("leave") or 0) + int(sm.get("absent") or 0),
                 "出勤率": sm.get("rate")}
        lark._batch(lark.T_ATT_SESS, ["+record-batch-update", "--json",
                                      json.dumps({"update_records": {session_id: patch}},
                                                 ensure_ascii=False)])
        store.drop(f"lark:{lark.T_ATT_SESS}")
    except Exception:
        pass
    store.put(f"attdet:{course_registry.current_id()}:{session_id}", fresh)
    return {"ok": True, "markNote": msg, **fresh}


@router.get("/attendance/{session_id}")
def attendance_detail(session_id: str, force: bool = False):
    """点名明细：场次表 + 异常表 + 学生表拼出（飞书为唯一数据源）。

    明细每次都要拼三张表，直接打飞书很慢，这里按 5 分钟缓存；强制刷新才回源。
    """
    key = f"attdet:{course_registry.current_id()}:{session_id}"
    if not force:
        hit, _at = store.get(key, 300)
        if hit:
            return {**hit, "source": "snapshot", "note": (hit.get("note") or "") + " · 缓存 5 分钟"}
        # 本地库已有同步过的明细就直接用，避免每次打开都要串行打飞书
        loc = store.attendance(session_id)
        if loc and loc["records"]:
            return _detail_payload(session_id, loc["records"], loc["summary"] or summarize(loc["records"]),
                                  loc["phrase"] or "", "db",
                                  "本地库（打开更快；要最新请点刷新回源飞书）",
                                  fetched_at=_fmt(loc.get("updated")))
        # 本地没有完整明细时，用「花名册 + 考勤异常镜像」当场拼一份，绝不为了显示明细去读飞书
        syn = store.attendance_synth(session_id)
        if syn and syn["records"]:
            payload = _detail_payload(session_id, syn["records"], summarize(syn["records"]),
                                      "", "db", syn["note"], fetched_at=_fmt(syn["updated"]))
            payload["partial"] = True
            return payload

    # 强制回源前先看一眼飞书还能不能用：登录态失效或刚回源过，就直接给缓存/本地库，
    # 别让用户干等 10 多秒，也别把 IP 打到飞书限频
    if force:
        blocked, why = lark.read_blocked()
        if not blocked:
            blocked, why = lark.live_recently()
        if blocked:
            snap, _at = store.get(key, 6 * 3600)
            if snap:
                return {**snap, "source": "snapshot",
                        "note": (snap.get("note") or "") + f" · {why}，显示最近一次快照"}
            hit = store.attendance(session_id)
            if hit and hit["records"]:
                return _detail_payload(session_id, hit["records"], hit["summary"],
                                       hit["phrase"], "db",
                                       f"{why}，已显示本地库版本",
                                       fetched_at=_fmt(hit.get("updated")))
            syn = store.attendance_synth(session_id)
            if syn and syn["records"]:
                payload = _detail_payload(session_id, syn["records"], summarize(syn["records"]),
                                          "", "db", f"{why}，已用本地镜像拼装明细",
                                          fetched_at=_fmt(syn["updated"]))
                payload["partial"] = True
                return payload
            raise HTTPException(status_code=503, detail=f"飞书读取暂时不可用：{why}")

    payload, note, _src = lark.attendance_detail(session_id, force)
    if payload:
        payload.setdefault("fetchedAt", _now_str())
        store.put(key, payload)
        return payload

    # 读不到时区分「场次不存在」与「飞书临时读取失败」，别把接口波动说成登录态问题
    if note and ("没有这场签到" not in note):
        syn = store.attendance_synth(session_id)
        if syn and syn["records"]:
            payload = _detail_payload(session_id, syn["records"], summarize(syn["records"]),
                                      "", "db", f"飞书读取失败（{note}），已用本地镜像拼装明细",
                                      fetched_at=_fmt(syn["updated"]))
            payload["partial"] = True
            return payload
        raise HTTPException(status_code=503, detail=f"飞书读取暂时失败：{note}")
    hit = store.attendance(session_id)
    if hit and hit["records"]:
        return _detail_payload(session_id, hit["records"], hit["summary"], hit["phrase"],
                               "db", f"飞书读取失败（{note}），显示本地库版本")
    syn = store.attendance_synth(session_id)
    if syn and syn["records"]:
        payload = _detail_payload(session_id, syn["records"], summarize(syn["records"]),
                                  "", "db", f"飞书读取失败（{note}），已用本地镜像拼装明细",
                                  fetched_at=_fmt(syn["updated"]))
        payload["partial"] = True
        return payload

    s = next((x for x in mock.SESSIONS if x["id"] == session_id), None)
    if s:
        records = mock.TODAY_DETAIL
        return {"session": s, "records": records, "summary": summarize(records),
                "phrase": build_report_phrase(records, s.get("class", ""), s.get("session", ""),
                                              s.get("course", "")),
                "source": "fallback", "note": note}
    raise HTTPException(status_code=404, detail=note or "session not found")


def _detail_payload(session_id: str, records: list[dict], summary: dict | None,
                    phrase: str | None, source: str, note: str,
                    fetched_at: str = "") -> dict:
    """统一明细返回结构；班名/节次优先取场次表，退到 act_map。"""
    meta = store.session_meta(session_id) or {}
    act_map, _ = store.get("act_map")
    m = (act_map or {}).get(session_id) or {}
    className = meta.get("className") or m.get("className") or ""
    session = meta.get("session") or m.get("session") or ""
    course = meta.get("course") or m.get("course") or ""
    day = meta.get("date") or m.get("day") or ""
    label = meta.get("label") or f"{day} · {m.get('hhmm', '')} · {className}"
    return {"session": {"id": session_id, "label": label, "className": className,
                        "session": session, "course": course,
                        "state": meta.get("state") or ("running" if day == datetime.now().strftime("%m-%d") else "done")},
            "records": records,
            "summary": summary or summarize(records),
            "phrase": phrase or build_report_phrase(records, className, session or "本节课", course),
            "source": source,
            "fetchedAt": fetched_at or _now_str(),
            "note": note}


META_FIELDS = {"学号", "姓名", "行政班", "已得分", "总成绩", "已录项数", "未录项数",
               "核心项目均分", "均分数值", "关联学生"}


@router.get("/scores")
def scores(cls: str = "计网25级01班", task: str = "", force: bool = False):
    """过程性成绩：本地库优先（飞书读完即落库），force=true 才回源飞书。"""
    cls_key = _norm_class(cls)
    if not force:
        tasks, rows, updated = store.read_scores(cls_key)
        if rows:
            return {"class": cls, "task": task, "tasks": tasks, "rows": rows,
                    "classes": store.score_classes(), "slots": _slots_of(rows, tasks),
                    "source": "db", "updatedAt": _fmt(updated),
                    "note": f"本地库 · {len(rows)} 人 · {len(tasks)} 个项目"}

    rec, note, src = lark.cached_records(lark.T_PRACTICE, force)
    if not rec:
        # 飞书读不到时先退本地库副本，绝不用演示数据顶替真实成绩
        tasks, rows, updated = store.read_scores(cls_key)
        if rows:
            return {"class": cls, "task": task, "tasks": tasks, "rows": rows,
                    "classes": store.score_classes(), "slots": _slots_of(rows, tasks),
                    "source": "db", "updatedAt": _fmt(updated),
                    "note": f"飞书读取失败（{note}），显示本地库副本 · 同步于 {_fmt(updated)}"}
        tasks = [{"key": t["label"], "label": t["label"]} for t in mock.TASKS]
        rows = [{"id": r["id"], "name": r["name"], "className": cls,
                 "scores": {t["label"]: r.get(k) for t, k in zip(mock.TASKS, ("t8", "t10", "t17", "t20"))},
                 "earned": sum(v for k, v in r.items() if k in ("t8", "t10", "t17", "t20") and v),
                 "avg": 0, "recorded": 0, "missing": 0, "level": "D"}
                for r in mock.SCORE_ROWS]
        return {"class": cls, "task": task, "tasks": tasks, "rows": rows, "classes": [],
                "slots": len(tasks), "source": "fallback",
                "note": f"飞书读取失败：{note}"}

    fields = [str(f) for f in (rec.get("fields") or [])]
    tasks = [{"key": f, "label": f.split(" ")[0]} for f in fields if f not in META_FIELDS]
    tasks.sort(key=lambda t: _task_no(t["label"]))
    all_rows = lark.row_to_dict(rec)

    classes = sorted({_norm_class(lark._text(r.get("行政班"))) for r in all_rows
                      if lark._text(r.get("行政班"))})
    picked = [r for r in all_rows if _norm_class(lark._text(r.get("行政班"))) == _norm_class(cls)]
    if not picked:
        picked = all_rows

    by_class: dict[str, list[dict]] = {}
    for r in all_rows:
        cn = _norm_class(lark._text(r.get("行政班"))) or cls_key
        row = {
            "id": lark._text(r.get("学号")),
            "name": lark._text(r.get("姓名")),
            "className": cn,
            "scores": {t["key"]: lark._num(r.get(t["key"])) for t in tasks},
            "earned": lark._num(r.get("已得分")),
            "avg": lark._num(r.get("总成绩")),
            "recorded": lark._num(r.get("已录项数")),
            "missing": lark._num(r.get("未录项数")),
        }
        row["level"] = level_of(row["avg"] or 0, 100)
        by_class.setdefault(cn, []).append(row)

    for cn, rs in by_class.items():
        rs.sort(key=lambda x: x["id"])
        store.replace_scores(cn, tasks, rs)

    out = by_class.get(cls_key) or (next(iter(by_class.values())) if by_class else [])
    classes = sorted(by_class) or store.score_classes()
    tail = "实时读取" if src == "live" else note
    return {"class": cls, "task": task, "tasks": tasks, "rows": out, "classes": classes,
            "slots": _slots_of(out, tasks), "source": src, "updatedAt": _now_str(),
            "note": f"飞书实操成绩表 · {len(out)} 人 · {len(tasks)} 个项目 · {tail}"}


@router.post("/scores/quick")
def scores_quick(payload: dict = Body(...)):
    """快速登记：选了项目 → 写实操成绩表；只有加减分 → 写课堂表现成绩表。

    只写当前用户有权限的两张表，写入成功后清缓存并让前端刷新。
    """
    who = str(payload.get("who") or "").strip()
    task = str(payload.get("task") or "").strip()
    reason = str(payload.get("reason") or "").strip()
    cls = str(payload.get("cls") or "").strip()
    raw = payload.get("score")
    try:
        score = float(raw) if raw not in (None, "") else None
    except (TypeError, ValueError):
        return {"ok": False, "error": "分数必须是数字"}
    if not who:
        return {"ok": False, "error": "请填写学号或姓名"}
    data, note = lark.quick_register(who, task, score, reason, cls,
                                     dry=bool(payload.get("dry")))
    if data is None:
        return {"ok": False, "error": note}
    if not payload.get("dry"):        # 写完飞书后异步补一次本地库同步
        from app import sync
        sync.kick("write")
    return {"ok": True, "data": data}


@router.post("/scores/quick_batch")
def scores_quick_batch(payload: dict = Body(...)):
    """批量登记：一次提交多行「学号 分数」（可带姓名/加减分原因）。

    逐条走 quick_register，单条失败不影响其它条；返回逐条结果汇总。
    """
    items = payload.get("items") or []
    if not isinstance(items, list) or not items:
        return {"ok": False, "error": "没有可提交的记录"}
    task = str(payload.get("task") or "").strip()
    reason = str(payload.get("reason") or "").strip()
    cls = str(payload.get("cls") or "").strip()
    dry = bool(payload.get("dry"))
    norm = []
    for it in items[:200]:
        it = it or {}
        who = str(it.get("who") or "").strip()
        raw = it.get("score")
        try:
            score = float(raw) if raw not in (None, "") else None
        except (TypeError, ValueError):
            norm.append({"who": who, "bad": "分数必须是数字"})
            continue
        if not who:
            norm.append({"who": who, "bad": "学号/姓名为空"})
            continue
        norm.append({"who": who, "score": score})
    good = [n for n in norm if "bad" not in n]
    res = lark.quick_register_batch(good, task, reason, cls, dry=dry) if good else {
        "ok": False, "results": []}
    results = [{"who": n["who"], "ok": False, "error": n["bad"]} for n in norm if "bad" in n] + \
              list(res.get("results") or [])
    if res.get("error"):
        return {"ok": False, "error": res["error"], "results": results}
    done = sum(1 for r in results if r["ok"])
    if done and not dry:
        from app import sync
        sync.kick("batch-write")
    return {"ok": done > 0, "done": done, "failed": len(results) - done,
            "results": results, "dry": dry}


@router.post("/agent/tasks")
def agent_task_add(payload: dict = Body(...)):
    """页面点「发送执行」：把指令放进本地队列，等定时任务接单。"""
    text = str(payload.get("text") or "").strip()
    if not text:
        return {"ok": False, "error": "指令为空"}
    task = agent.add_task(text, str(payload.get("page") or ""),
                          str(payload.get("cls") or ""), str(payload.get("note") or ""))
    return {"ok": True, "task": task}


@router.get("/agent/tasks")
def agent_task_list(status: str = "", limit: int = 20):
    return {"ok": True, "items": agent.list_tasks(status, max(1, min(limit, 60)))}


@router.post("/agent/tasks/{tid}/claim")
def agent_task_claim(tid: str):
    """定时任务接单用：第一条执行者拿到 running，避免重复跑同一指令。"""
    task = agent.claim_task(tid)
    return {"ok": bool(task), "task": task or {}}


@router.post("/agent/tasks/{tid}/done")
def agent_task_done(tid: str, payload: dict = Body(...)):
    ok = agent.finish_task(tid, str(payload.get("result") or ""), bool(payload.get("ok", True)))
    return {"ok": ok}


@router.get("/agent/status")
def agent_status():
    """AI 助手配置状态与工具清单（前端据此决定显示启用还是提示配置）。"""
    return agent.status()


@router.post("/agent/chat")
def agent_chat(payload: dict = Body(...)):
    """对话入口：模型选工具 → 后端执行只读工具 → 回一段结论。

    当前只读；写操作一律回预览，需在页面上确认（P2 再接确认门禁）。
    """
    msgs = payload.get("messages") or []
    if not isinstance(msgs, list) or not msgs:
        return {"ok": False, "error": "messages 不能为空"}
    clean = [{"role": m.get("role", "user"), "content": str(m.get("content") or "")[:2000]}
             for m in msgs if m.get("content")]
    if not clean:
        return {"ok": False, "error": "没有有效消息"}
    return agent.chat(clean)


# ---------- 学生端（手机 H5）：账号密码登录，只读本人过程性成绩 ----------
from app import student_auth as sa  # noqa: E402


def _student_card(sid: str):
    return store.test_card() if sid == sa.TEST_SID else store.student_card(sid)


def _warnings(card: dict) -> list[dict]:
    sm, warns = card["summary"], []
    if sm["total"] is not None and sm["total"] < 60:
        warns.append({"code": "total", "label": "综合不及格",
                      "hint": f"当前 {sm['total']:.2f} 分，距及格线还差 {60 - sm['total']:.2f} 分"})
    if sm["practice"] is not None and sm["practice"] < 60:
        warns.append({"code": "practice", "label": "实操不及格",
                      "hint": f"实操均分 {sm['practice']:.2f}，优先补齐已布置任务"})
    if sm["attendance"] is not None and sm["attendance"] < 60:
        warns.append({"code": "attendance", "label": "出勤得分偏低",
                      "hint": f"出勤得分 {sm['attendance']:.2f}，注意按时签到"})
    if sm["projectDone"] is not None and sm["projectDone"] < 0.15:
        warns.append({"code": "project", "label": "项目完成严重滞后",
                      "hint": f"项目完成度 {sm['projectDone'] * 100:.0f}%，已录 {card['practice']['recorded']} 项"})
    return warns


@router.post("/student/login")
def student_login(payload: dict = Body(...)):
    """账号=学号，初始密码 scsh1234；首次登录 mustChange=true。"""
    sid = str(payload.get("sid") or "").strip().upper()
    pwd = str(payload.get("password") or "").strip()
    if not sid or not pwd:
        return {"ok": False, "error": "请输入学号和密码"}
    card = _student_card(sid)
    if not card:
        return {"ok": False, "error": "没有找到该学号，请核对后重试（示例：2025010155）"}
    acct = store.auth_get(sid)
    if not acct:
        store.auth_save(sid, sa.hash_pwd(sa.INIT_PWD), 1, 1 if sid == sa.TEST_SID else 0)
        acct = store.auth_get(sid)
    if not sa.verify_pwd(pwd, acct["pwd_hash"]):
        return {"ok": False, "error": "账号或密码不正确"}
    return {"ok": True, "token": sa.issue_token(sid), "sid": sid,
            "name": card["student"]["name"], "className": card["student"]["className"],
            "mustChange": bool(acct["must_change"]), "isTest": bool(acct["is_test"])}


@router.post("/student/change-password")
def student_change_password(payload: dict = Body(...), authorization: str = Header(default="")):
    sid = sa.sid_of(authorization)
    if not sid:
        raise HTTPException(status_code=401, detail="登录已失效，请重新登录")
    pwd = str(payload.get("password") or "").strip()
    why = sa.pwd_error(pwd)
    if why:
        return {"ok": False, "error": why}
    store.auth_save(sid, sa.hash_pwd(pwd), 0, 1 if sid == sa.TEST_SID else 0)
    return {"ok": True, "token": sa.issue_token(sid), "mustChange": False}


@router.get("/student/me")
def student_me(authorization: str = Header(default="")):
    """学生端只读本人数据；学号从 token 取，不再接受前端传 sid。"""
    sid = sa.sid_of(authorization)
    if not sid:
        raise HTTPException(status_code=401, detail="登录已失效，请重新登录")
    card = _student_card(sid)
    if not card:
        return {"ok": False, "error": "没有找到本人成绩数据，请联系老师"}
    return {"ok": True, "source": "db", "isTest": sid == sa.TEST_SID, **card,
            "warnings": _warnings(card)}


# ---------- 学生账号管理（教师端；本地部署，暂不校验教师身份） ----------
@router.get("/student/accounts")
def student_accounts(cls: str = ""):
    rows = store.auth_accounts(cls)
    return {"ok": True, "accounts": rows, "stats": store.auth_stats()}


@router.post("/student/accounts/init")
def student_accounts_init(payload: dict = Body(default={})):
    """批量初始化：只给还没账号的学生开通初始密码，不动已改过密码的。"""
    cls = str((payload or {}).get("cls") or "")
    rows = [r for r in store.auth_accounts() if not r["isTest"] and (not cls or r["className"] == cls)]
    # auth_accounts 已按班过滤；这里再按 cls 收口，兼容不传 cls 的全量初始化
    students = [{"student_no": r["sid"]} for r in rows]
    n = store.auth_init_many(students, sa.hash_pwd(sa.INIT_PWD))
    return {"ok": True, "created": n, "cls": cls, "initPwd": sa.INIT_PWD, "stats": store.auth_stats()}


@router.post("/student/accounts/reset")
def student_accounts_reset(payload: dict = Body(...)):
    """教师重置某学生密码为初始密码，并要求其下次登录改密。"""
    sid = str(payload.get("sid") or "").strip().upper()
    if not sid:
        return {"ok": False, "error": "请指定学号"}
    if not _student_card(sid):
        return {"ok": False, "error": "没有找到该学号"}
    store.auth_save(sid, sa.hash_pwd(sa.INIT_PWD), 1, 1 if sid == sa.TEST_SID else 0)
    return {"ok": True, "sid": sid, "initPwd": sa.INIT_PWD}


# ---------- 教师登录（保护工作台接口） ----------
from app import teacher_auth as ta  # noqa: E402


@router.post("/teacher/login")
def teacher_login(payload: dict = Body(...)):
    username = str(payload.get("username") or "").strip()
    pwd = str(payload.get("password") or "").strip()
    if not username or not pwd:
        return {"ok": False, "error": "请输入账号和密码"}
    acct = store.teacher_get(username)
    if not acct or not ta.verify_pwd(pwd, acct["pwd_hash"]):
        return {"ok": False, "error": "账号或密码不正确"}
    return {"ok": True, "token": ta.issue_token(username), "username": username,
            "name": acct["name"], "mustChange": bool(acct["must_change"])}


@router.get("/teacher/me")
def teacher_me(authorization: str = Header(default="")):
    username = ta.user_of(authorization)
    acct = store.teacher_get(username) if username else None
    if not acct:
        raise HTTPException(status_code=401, detail="教师登录已失效，请重新登录")
    return {"ok": True, "username": username, "name": acct["name"],
            "mustChange": bool(acct["must_change"])}


@router.post("/teacher/change-password")
def teacher_change_password(payload: dict = Body(...), authorization: str = Header(default="")):
    username = ta.user_of(authorization)
    acct = store.teacher_get(username) if username else None
    if not acct:
        raise HTTPException(status_code=401, detail="教师登录已失效，请重新登录")
    pwd = str(payload.get("password") or "").strip()
    why = sa.pwd_error(pwd)
    if why:
        return {"ok": False, "error": why}
    store.teacher_save(username, acct["name"], sa.hash_pwd(pwd), 0)
    return {"ok": True, "token": ta.issue_token(username), "mustChange": False}




# ---------- 学生成绩预警邮件（P2）：预览 / 试发 / 发送 / 邮箱覆盖 ----------
@router.get("/notify/preview")
def notify_preview(cls: str = "", includeSent: bool = False):
    """今天会发给谁、发什么、为什么跳过（dry run，不发信）。"""
    from app import alert
    q = alert.queue(_norm_class(cls) if cls else "", include_sent=includeSent)
    preview = []
    for it in q["items"][:40]:
        preview.append({"sid": it["sid"], "name": it["name"], "className": it["className"],
                        "email": it["email"], "total": it["total"],
                        "subject": alert.subject_of(it),
                        "alerts": [{"code": a["code"], "label": a["label"], "hint": a["hint"]}
                                   for a in it["alerts"]],
                        "body": alert.body_of(it)})
    return {"ok": True, "queue": len(q["items"]), "skipped": q["skipped"], "checked": q["checked"],
            "ready": q["ready"], "smtpUser": q["smtpUser"], "hour": q["hour"],
            "dedupeDays": q["dedupeDays"], "items": preview}


@router.post("/notify/run")
def notify_run(dry: bool = True, limit: int = 0):
    """执行一次发送；dry=true 只出清单。真发会写 notify_log。"""
    from app import alert
    return {"ok": True, **alert.run(dry=dry, limit=limit)}


@router.post("/notify/test")
def notify_test(sid: str = ""):
    """给指定学号发一封测试邮件，验证 SMTP 与正文样式。"""
    from app import alert
    res = alert.test_send(sid)
    return {"ok": res.get("ok", False), **res}


@router.get("/notify/contacts")
def notify_contacts():
    """邮箱覆盖率：总体与学生名单缺口。"""
    from app import alert
    cfg = alert.conf()
    stats = store.contact_stats()
    return {"ok": True, "ready": cfg["ready"], "smtpUser": cfg["SMTP_USER"],
            "hour": cfg["ALERT_HOUR"], **stats}


@router.post("/notify/contacts")
def notify_contacts_import(payload: dict = Body(...)):
    """批量写入学号-邮箱（CSV 导入脚本也走这里）。payload: {rows:[{sid,name,email}]}"""
    rows = payload.get("rows") or []
    n = store.upsert_contacts(rows, source=payload.get("source") or "api")
    return {"ok": True, "written": n, **store.contact_stats()}


@router.get("/notify/logs")
def notify_logs(n: int = 30):
    return {"ok": True, "rows": store.alert_logs(n)}


@router.get("/scores/summary")
def scores_summary(cls: str = "", force: bool = False):
    """综合成绩：读「学生表」的总分与各分项（课堂表现、出勤、实操均分、项目完成度）。

    默认读本地库（后台每 5 分钟同步一次），force=true 才回源飞书并刷新本地库。
    """
    if not force:
        rows, updated = store.read_summary(_norm_class(cls))
        if rows:
            return {"ok": True, "rows": rows, "classes": store.summary_classes(),
                    "source": "db", "note": f"本地库 · {len(rows)} 人"}
    rec, note, src = lark.cached_records(lark.T_STU, force)
    if not rec:
        return {"ok": False, "error": f"飞书学生表读取失败：{note}", "rows": [], "classes": []}
    rows = lark.row_to_dict(rec)
    keys = {
        "id": "学号", "name": "学生姓名", "className": "班级",
        "classroom": "课堂表现得分", "attendance": "出勤得分",
        "practice": "实操平均分", "projectDone": "项目完成度",
        "projectScore": "项目完成度得分", "total": "总分", "rank": "排名",
    }
    by_class: dict[str, list[dict]] = {}
    for r in rows:
        cn = _norm_class(lark._text(r.get(keys["className"])))
        if not cn:
            continue
        by_class.setdefault(cn, []).append({
            "id": lark._text(r.get(keys["id"])),
            "name": lark._text(r.get(keys["name"])),
            "className": cn,
            "classroom": lark._num(r.get(keys["classroom"])),
            "attendance": lark._num(r.get(keys["attendance"])),
            "practice": lark._num(r.get(keys["practice"])),
            "projectDone": lark._num(r.get(keys["projectDone"])),
            "projectScore": lark._num(r.get(keys["projectScore"])),
            "total": lark._num(r.get(keys["total"])),
            "rank": lark._num(r.get(keys["rank"]))
        })
    for cn, rs in by_class.items():
        rs.sort(key=lambda x: (-(x["total"] or 0), x["id"]))
        store.replace_summary(cn, rs)
    out, updated = store.read_summary(_norm_class(cls))
    return {"ok": True, "rows": out, "classes": store.summary_classes(),
            "source": src, "note": f"飞书学生表 · {len(out)} 人 · 同步于 {_fmt(updated)}"}


@router.get("/scores/classroom")
def scores_classroom(cls: str = "", limit: int = 80, force: bool = False):
    """课堂表现：读「课堂表现成绩表」的加减分明细，按学生汇总。

    默认读本地库（聚合已在库里算好），force=true 才回源飞书并刷新本地库。
    """
    if not force:
        records, students, reasons, updated = store.read_classroom(_norm_class(cls), limit)
        if students:
            return {"ok": True, "records": records, "students": students, "reasons": reasons,
                    "classes": store.classroom_classes(), "source": "db",
                    "note": f"本地库 · {len(students)} 人 · {len(records)} 条明细"}
    rec, note, src = lark.cached_records(lark.T_CLASSROOM, force)
    if not rec:
        return {"ok": False, "error": f"飞书课堂表现成绩表读取失败：{note}",
                "records": [], "students": [], "classes": []}
    rows = lark.row_to_dict(rec)
    by_class: dict[str, list[dict]] = {}
    for r in rows:
        cn = _norm_class(lark._text(r.get("班级")))
        if not cn:
            continue
        by_class.setdefault(cn, []).append({
            "sid": lark._text(r.get("学号")),
            "name": lark._text(r.get("姓名")),
            "className": cn,
            "date": lark._d10(r.get("考核日期")),
            "delta": lark._num(r.get("加减分项")) or 0,
            "reason": lark._text(r.get("加减分原因")) or "未注明",
            "rater": lark._text(r.get("评分人")),
        })
    for cn, rs in by_class.items():
        store.replace_classroom(cn, rs)
    records, students, reasons, updated = store.read_classroom(_norm_class(cls), limit)
    return {"ok": True, "records": records, "students": students, "reasons": reasons,
            "classes": store.classroom_classes(), "source": src,
            "note": f"飞书课堂表现成绩表 · {len(students)} 人 · 同步于 {_fmt(updated)}"}


def _slots_of(rows: list[dict], tasks: list[dict]) -> int:
    if rows and rows[0].get("recorded") is not None:
        try:
            return int(rows[0]["recorded"] + rows[0]["missing"])
        except (TypeError, ValueError):
            pass
    return len(tasks)


_CN_DIGIT = {"零": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
             "六": 6, "七": 7, "八": 8, "九": 9}


def _task_no(label: str) -> int:
    """「任务二十三」→ 23；拿不到数字的排到最后。"""
    import re
    s = re.sub(r"^任务", "", label.strip())
    if s.isdigit():
        return int(s)
    if "十" in s:
        head, _, tail = s.partition("十")
        tens = _CN_DIGIT.get(head, 1) if head else 1
        ones = _CN_DIGIT.get(tail, 0) if tail else 0
        return tens * 10 + ones
    return _CN_DIGIT.get(s, 999)


def _norm_class(name: str) -> str:
    """统一成飞书表里的写法「计网25级01班」——飞书是唯一数据源，页面、接口、本地库全用它。

    学习通后台写的是「25级计网01班」，只在调用学习通接口时出现，进出边界由
    attendance_sync._feishu_class 转换，不在展示层保留第二种写法。
    """
    import re
    s = (name or "").strip().replace(" ", "")
    m = re.match(r"^(\d+级)(计[网应])(.+)$", s)
    return f"{m.group(2)}{m.group(1)}{m.group(3)}" if m else s


@router.get("/reports")
def reports():
    return {"items": mock.REPORTS, "commentSample": mock.SAMPLE_COMMENT, "tail": TAIL}


@router.get("/reports/{report_id}")
def report_detail(report_id: str):
    r = next((x for x in mock.REPORTS if x["id"] == report_id), None)
    if not r:
        raise HTTPException(status_code=404, detail="report not found")
    return {"report": r, "commentCheck": check_comment(mock.SAMPLE_COMMENT)}


# ---------- 校友邦周志（只读） ----------
class XybKeepaliveIn(BaseModel):
    enabled: Optional[bool] = None
    intervalMin: Optional[int] = None
    startHour: Optional[int] = None
    endHour: Optional[int] = None


@router.get("/xyb/session")
def xyb_session():
    """校友邦登录态：是否已登录、心跳上次结果、cookie 快照时间、保活设置。"""
    return xyb.keepalive_status()


@router.post("/xyb/session/ping")
def xyb_session_ping():
    res = xyb.session_ping()
    res["browserUp"] = xyb.available()
    return res


@router.post("/xyb/session/save")
def xyb_session_save():
    """手动记住当前登录（导出 cookie 快照）。"""
    return xyb.session_save()


@router.post("/xyb/session/open")
def xyb_session_open():
    """启动/前置专用 Chrome，供用户在该窗口登录一次。"""
    return xyb.open_browser()


@router.post("/xyb/session/keepalive")
def xyb_session_keepalive(body: XybKeepaliveIn):
    """心跳保活设置：默认 10 分钟一次，只在 7–23 点跑，可关。"""
    cfg = xyb.keepalive_save(body.model_dump())
    return {"ok": True, **cfg}


class XybCredsIn(BaseModel):
    school: str = ""
    account: str = ""
    password: str = ""


class XybLoginIn(BaseModel):
    wait: int = 180


@router.post("/xyb/session/credentials")
def xyb_session_credentials(body: XybCredsIn):
    """保存校友邦账号密码（密码 DPAPI 加密落盘，不回传明文）。"""
    return xyb.credentials_save(body.school, body.account, body.password)


@router.delete("/xyb/session/credentials")
def xyb_session_credentials_clear():
    return xyb.credentials_clear()


@router.post("/xyb/session/login")
def xyb_session_login(body: XybLoginIn):
    """一键登录：代填学校/账号/密码并点登录，验证码需人工点，后台等结果。"""
    return xyb.login_prefill(wait=max(0, min(int(body.wait or 0), 600)))


@router.get("/xyb/state")
def xyb_state():
    """专用浏览器是否在线、当前学年/学期、各状态篇数。"""
    data = xyb.state()
    data["browserUp"] = xyb.available()
    if not data.get("browserUp"):
        data.setdefault("error", "专用 Chrome 未启动（需 --remote-debugging-port=9222）")
    return data


@router.get("/xyb/blogs")
def xyb_blogs(status: str = "wait", limit: int = 200):
    """周志列表：status=wait/pass/return/all。只读，不含正文。"""
    if status not in ("wait", "pass", "return", "all"):
        raise HTTPException(status_code=400, detail="status 只能是 wait/pass/return/all")
    return xyb.blogs(status, limit)


@router.get("/xyb/blog")
def xyb_blog(sid: str, week: str = ""):
    """单个学生的某一篇周志正文（week 省略时取当前选中的那篇）。"""
    if not sid:
        raise HTTPException(status_code=400, detail="缺少学号 sid")
    return xyb.blog(sid, week)


@router.get("/xyb/pending")
def xyb_pending(max_items: int = 10):
    """待批阅周志 + 正文（供 AI 生成评语）。"""
    return xyb.pending(max(1, min(max_items, 30)))


class XybApproveIn(BaseModel):
    sid: str
    score: float = 85
    comment: str
    name: str = ""
    title: str = ""
    source: str = "manual"


XYB_CMT_MIN, XYB_CMT_MAX = 160, 220
XYB_CMT_TAIL = "加油！在外实习注意安全哦！"
XYB_SCORE_MIN, XYB_SCORE_MAX = 60, 95


def _check_xyb_comment(comment: str, score: float) -> str:
    """批语口径只在这里定义一次：160–220 字、固定尾句、分数 60–95。不合格不放行。"""
    text = "".join((comment or "").split())
    if len(text) < XYB_CMT_MIN or len(text) > XYB_CMT_MAX:
        raise HTTPException(status_code=422,
                            detail=f"评语需 {XYB_CMT_MIN}–{XYB_CMT_MAX} 字，当前 {len(text)} 字")
    if not (comment or "").strip().endswith(XYB_CMT_TAIL):
        raise HTTPException(status_code=422, detail=f"评语结尾需为「{XYB_CMT_TAIL}」")
    if not (XYB_SCORE_MIN <= float(score) <= XYB_SCORE_MAX):
        raise HTTPException(status_code=422,
                            detail=f"分数需在 {XYB_SCORE_MIN}–{XYB_SCORE_MAX} 之间")
    return comment


@router.post("/xyb/approve")
def xyb_approve(body: XybApproveIn):
    """写回批阅：先校验姓名与学号一致，再提交，最后回读操作记录核验，结果落库 xyb_review。"""
    if not body.sid or not body.comment.strip():
        raise HTTPException(status_code=400, detail="缺少学号或评语")
    _check_xyb_comment(body.comment, body.score)
    if not xyb.available():
        raise HTTPException(status_code=503, detail="专用 Chrome 未启动，无法写回校友邦")
    return xyb.approve(body.sid, body.score, body.comment, body.source, body.name, body.title)


@router.get("/xyb/reviews")
def xyb_reviews(limit: int = 60, sid: str = "", offset: int = 0, kw: str = "",
                ok: str = "", days: int = 0):
    """本地批阅记录（分页 + 关键字/结果/时间筛选），供工作台台账与导出。"""
    ok_flag = None
    if ok in ("1", "true", "ok"):
        ok_flag = True
    elif ok in ("0", "false", "fail"):
        ok_flag = False
    since = 0.0
    if days > 0:
        since = time.time() - days * 86400
    return store.xyb_reviews(
        limit=max(1, min(limit, 300)), sid=sid, offset=max(0, offset),
        kw=(kw or "").strip(), ok=ok_flag, since=since,
    )


@router.get("/xyb/progress")
def xyb_progress():
    """按学生汇总本地批阅情况（已批/平均分/最近批阅/失败次数），纯本地库，秒回。"""
    return {"items": store.xyb_progress()}


class XybDraftIn(BaseModel):
    sid: str
    title: str
    name: str = ""
    score: float | None = None
    comment: str = ""
    author: str = "teacher"


@router.get("/xyb/drafts")
def xyb_drafts():
    return {"items": store.xyb_drafts()}


@router.post("/xyb/drafts")
def xyb_draft_save(body: XybDraftIn):
    """保存/更新批语草稿；comment 为空表示删除该草稿。"""
    try:
        store.xyb_draft_save(body.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True}


@router.delete("/xyb/drafts")
def xyb_draft_delete(sid: str, title: str):
    store.xyb_draft_delete(sid, title)
    return {"ok": True}


class XybBatchIn(BaseModel):
    items: list[XybApproveIn]
    stopOnError: bool = False


@router.post("/xyb/approve-batch")
def xyb_approve_batch(body: XybBatchIn):
    """批量写回：逐篇串行执行（每篇都走姓名校验 + 回读核验），返回逐条结果。"""
    if not body.items:
        raise HTTPException(status_code=400, detail="没有要写回的篇目")
    if len(body.items) > 20:
        raise HTTPException(status_code=400, detail="单次最多 20 篇")
    if not xyb.available():
        raise HTTPException(status_code=503, detail="专用 Chrome 未启动，无法写回校友邦")
    results = []
    for it in body.items:
        if not it.sid or not it.comment.strip():
            results.append({"sid": it.sid, "ok": False, "error": "缺少学号或评语"})
            continue
        try:
            _check_xyb_comment(it.comment, it.score)
        except HTTPException as e:
            results.append({"sid": it.sid, "name": it.name, "ok": False, "verified": False,
                            "error": str(e.detail)})
            continue
        r = xyb.approve(it.sid, it.score, it.comment, it.source or "batch", it.name, it.title)
        ok = bool(r.get("ok"))
        if ok:
            store.xyb_draft_delete(it.sid, it.title)
        results.append({"sid": it.sid, "name": r.get("name") or it.name, "ok": ok,
                        "verified": bool(r.get("verified")), "error": r.get("error", "")})
        if not ok and body.stopOnError:
            break
    done = sum(1 for r in results if r["ok"])
    return {"ok": done == len(results), "done": done, "total": len(results), "results": results}


SCHED_FILE = Path(__file__).resolve().parent.parent / "data" / "xyb_scheduler.json"


@router.get("/xyb/scheduler")
def xyb_scheduler_get():
    """批阅状态：由本地批阅记录与同步记录推导。

    自动批阅定时任务已停用，不再依赖任务主动上报，避免页面长期显示「未运行」。
    """
    try:
        data = json.loads(SCHED_FILE.read_text(encoding="utf-8"))
    except Exception:
        data = {}
    last = store.xyb_last_review()
    sync = store.xyb_sync_latest()
    data["auto"] = False
    data["autoNote"] = "自动批阅已停用，改为手动 / 批量批阅"
    data["plan"] = "手动批阅"
    if last:
        data["lastRun"] = last["at"]
        data["lastOk"] = last["ok"]
        data["lastName"] = last["name"]
        data["lastSource"] = last["source"]
        data["lastCount"] = last["count"]
    data.setdefault("lastRun", "")
    data.setdefault("lastOk", None)
    data.setdefault("lastCount", 0)
    data["lastSync"] = (sync or {}).get("finishedAt") or ""
    data["lastSyncNote"] = (sync or {}).get("message") or ""
    return data


class XybSchedIn(BaseModel):
    lastRun: str = ""
    lastOk: bool | None = None
    lastCount: int = 0
    note: str = ""


@router.post("/xyb/scheduler")
def xyb_scheduler_post(body: XybSchedIn):
    """定时任务执行完写入健康度（供工作台展示）。"""
    payload = {
        "plan": "每天 20:40 自动批阅",
        "lastRun": body.lastRun or datetime.now().strftime("%Y-%m-%d %H:%M"),
        "lastOk": body.lastOk,
        "lastCount": body.lastCount,
        "note": body.note,
        "updatedAt": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    SCHED_FILE.parent.mkdir(parents=True, exist_ok=True)
    SCHED_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, **payload}


# ---------------------------------------------------------------- 周志本地镜像
@router.post("/xyb/sync")
def xyb_sync(sid: str = "", students: int = 50, max_weeks: int = 45):
    """启动后台镜像同步（限速抓取，结果写 SQLite）。sid 传学号可只同步一个人。"""
    if not xyb.available():
        raise HTTPException(status_code=503, detail="专用 Chrome 未启动，无法同步")
    res = xyb.sync_start(kind="deep" if not sid else f"deep:{sid}", sid=sid,
                         students=max(1, min(students, 60)), max_weeks=max(1, min(max_weeks, 60)))
    if res.get("running"):
        raise HTTPException(status_code=409, detail=res.get("error") or "已有同步任务")
    return res


@router.get("/xyb/sync")
def xyb_sync_status():
    """最近一次同步任务的状态（含进度），用于页面进度条。"""
    latest = store.xyb_sync_latest()
    return {"running": bool(latest and latest["status"] == "running"), "latest": latest}


XYB_PLAN_FILE = Path(__file__).resolve().parent.parent / "data" / "xyb_plan.json"


def _xyb_plan(students: list[dict]) -> dict:
    """实习周期口径：起算日 + 应交周数。

    起算日优先取配置，其次按镜像里最早的提交日推断（老师一开学就会催第一篇）；
    应交周数以平台给的 need 为准（当前 28 周），配置可覆盖。
    """
    try:
        cfg = json.loads(XYB_PLAN_FILE.read_text(encoding="utf-8"))
    except Exception:
        cfg = {}
    start = str(cfg.get("startDate") or "").strip()
    source = "配置"
    if not start:
        raw = store.xyb_earliest_submit()
        if raw:
            start = raw.replace(".", "-")
            source = "按最早提交推断"
    weeks = int(cfg.get("weeks") or 0) or max([int(s.get("need") or 0) for s in students] or [0]) or 28
    elapsed = 0
    if start:
        try:
            d0 = datetime.strptime(start[:10], "%Y-%m-%d").date()
            elapsed = (datetime.now().date() - d0).days // 7 + 1
        except ValueError:
            elapsed = 0
    elapsed = max(0, min(elapsed, weeks))
    return {"startDate": start, "weeks": weeks, "elapsedWeeks": elapsed, "source": source}


@router.get("/xyb/plan")
def xyb_plan_get():
    return _xyb_plan(store.xyb_students())


class XybPlanIn(BaseModel):
    startDate: str = ""
    weeks: int = 0


@router.post("/xyb/plan")
def xyb_plan_set(body: XybPlanIn):
    """设置实习起算日与应交周数（留空则恢复自动推断）。"""
    payload = {"startDate": (body.startDate or "").strip(), "weeks": int(body.weeks or 0)}
    XYB_PLAN_FILE.parent.mkdir(parents=True, exist_ok=True)
    XYB_PLAN_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, **_xyb_plan(store.xyb_students())}


@router.get("/xyb/mirror")
def xyb_mirror():
    """本地镜像概览：学生进度 + 数据时间 + 同步状态，全部读 SQLite（毫秒级）。"""
    rows = store.xyb_students()
    latest = store.xyb_sync_latest()
    data_at = max([r["fetchedAt"] for r in rows if r["fetchedAt"]] or [""])
    plan = _xyb_plan(rows)
    elapsed = plan["elapsedWeeks"]
    # 缺交按「实习已过周次」算，不是按整学期；否则前 20 多周指标永远飘红
    due = sum(min(elapsed, int(s["need"] or plan["weeks"])) for s in rows)
    due_done = sum(min(int(s["submit"] or 0), min(elapsed, int(s["need"] or plan["weeks"]))) for s in rows)
    missing = sum(max(0, min(elapsed, int(s["need"] or plan["weeks"])) - int(s["submit"] or 0)) for s in rows)
    counts = {
        "wait": sum(r["wait"] or 0 for r in rows),
        "pass": sum(r["pass"] or 0 for r in rows),
        "back": sum(r["back"] or 0 for r in rows),
        "all": sum(r["submit"] or 0 for r in rows),
        "mirrored": sum(r["mirrored"] or 0 for r in rows),
        "due": due,
        "dueDone": due_done,
        "missing": missing,
    }
    return {"students": rows, "counts": counts, "dataAt": data_at, "plan": plan,
            "sync": latest, "running": bool(latest and latest["status"] == "running"),
            "lastReview": store.xyb_last_review()}


@router.get("/xyb/missing")
def xyb_missing():
    """本期缺交名单：应交/已交/缺交 + 最后一次提交，供导出与提醒文案。"""
    rows = store.xyb_students()
    plan = _xyb_plan(rows)
    elapsed = plan["elapsedWeeks"]
    lasts = store.xyb_last_blogs()
    items = []
    for s in rows:
        due = min(elapsed, int(s["need"] or plan["weeks"]))
        submit = int(s["submit"] or 0)
        if due - submit <= 0:
            continue
        last = lasts.get(s["sid"]) or {}
        items.append({
            "sid": s["sid"], "name": s["name"], "due": due, "submit": submit,
            "miss": due - submit, "last": last.get("last", ""), "lastStatus": last.get("status", ""),
        })
    items.sort(key=lambda x: (-x["miss"], x["sid"]))
    return {"plan": plan, "items": items, "total": sum(x["miss"] for x in items), "people": len(items)}


@router.get("/xyb/mirror/blogs")
def xyb_mirror_blogs(sid: str = ""):
    """镜像里的周志正文（含本地评语与分数），按学生可选。"""
    items = store.xyb_blogs(sid)
    return {"items": items, "total": len(items)}


@router.get("/profession")
def profession():
    done = sum(1 for q in mock.QUALITY if q["state"] == "done")
    return {
        "quality": {"items": mock.QUALITY, "done": done, "total": len(mock.QUALITY)},
        "prep": {"items": mock.PREP},
        "hours": [
            {"className": c["className"], "course": c.get("course") or "—",
             "weekly": 4, "students": c["students"], "band": band_of(c["students"]),
             "converted": round(4 * band_of(c["students"])["coef"], 2)}
            for c in current_classes.classes()
        ],
    }


# ================================================================ 写入接口
# 采集脚本（Agent 定时任务）调用；工作台只负责展示与落库，不直接外呼学习通。

def _guard(token: str) -> None:
    if INGEST_TOKEN and token != INGEST_TOKEN:
        raise HTTPException(status_code=401, detail="ingest token 无效")


@router.post("/ingest/lessons")
def ingest_lessons(payload: dict = Body(...), x_ingest_token: str = Header(default="")):
    """写入某天课表：items 结构与 /lessons 返回的 items 完全一致。"""
    _guard(x_ingest_token)
    day = payload.get("date") or datetime.now().strftime("%Y-%m-%d")
    items = payload.get("items") or []
    if not isinstance(items, list):
        raise HTTPException(status_code=400, detail="items 必须是数组")
    rows = store.upsert_lessons(day, items, source=payload.get("source") or "agent")
    return {"ok": True, "rows": rows, "date": day}


@router.post("/ingest/sessions")
def ingest_sessions(payload: dict = Body(...), x_ingest_token: str = Header(default="")):
    """写入签到场次：items 结构与 /attendance/sessions 返回的 items 一致。"""
    _guard(x_ingest_token)
    items = payload.get("items") or []
    if not isinstance(items, list):
        raise HTTPException(status_code=400, detail="items 必须是数组")
    rows = store.upsert_sessions(items, source=payload.get("source") or "agent")
    return {"ok": True, "rows": rows}


@router.post("/ingest/attendance")
def ingest_attendance(payload: dict = Body(...), x_ingest_token: str = Header(default="")):
    """写入单场点名明细：session_id + records[]，可选 summary/phrase/note/session。"""
    _guard(x_ingest_token)
    session_id = str(payload.get("session_id") or "")
    if not session_id:
        raise HTTPException(status_code=400, detail="缺少 session_id")
    records = payload.get("records") or []
    if payload.get("session"):
        store.upsert_sessions([payload["session"]], source=payload.get("source") or "agent")
    rows = store.upsert_attendance(session_id, records, payload.get("summary"),
                                   payload.get("phrase"), payload.get("note") or "",
                                   payload.get("source") or "agent")
    return {"ok": True, "rows": rows, "session_id": session_id}


# ================================================================ 状态与运维
@router.get("/state")
def state(date: str = ""):
    """工作台首屏一次拿全：当天课表 + 近期场次 + 各块最后同步时间。"""
    day = date or datetime.now().strftime("%Y-%m-%d")
    lesson_items, lu = store.lessons(day)
    session_items, su = store.sessions(30)
    return {"date": day, "lessons": lesson_items, "sessions": session_items,
            "updatedAt": _fmt(lu or su), "sync": store.sync_state()}


@router.get("/sync")
def sync():
    return store.sync_state()


@router.post("/admin/backup")
def admin_backup(x_ingest_token: str = Header(default="")):
    _guard(x_ingest_token)
    path = store.backup_now()
    return {"ok": True, "path": path, **store.db_size()}


@router.get("/lessons/dates")
def lesson_dates():
    return {"items": store.lesson_dates()}


@router.get("/schedule")
def schedule():
    """今天的采集时刻表与完成情况（本地调度器，只读学习通）。"""
    from app import scheduler
    return {"items": scheduler.slots(), "source": "local-scheduler"}


@router.get("/sync/status")
def sync_status():
    """本地库镜像的同步状态：上次同步时间/耗时/结果，供页头展示。"""
    from app import sync
    return {"ok": True, **sync.status()}


@router.post("/sync/run")
def sync_run():
    """手动同步一次飞书成绩（页头「刷新飞书」调用）。"""
    from app import sync
    return sync.sync_all(reason="manual")


@router.post("/admin/collect")
def admin_collect(cmd: str = "full", x_ingest_token: str = Header(default="")):
    """手动触发一次采集（排障用）。"""
    _guard(x_ingest_token)
    from app import collect
    ok, lines = collect.run(cmd)
    return {"ok": ok, "command": cmd, "lines": lines}








