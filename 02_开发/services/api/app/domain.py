# -*- coding: utf-8 -*-
"""领域函数（与前端 src/domain/* 一一对应，两端口径必须一致）"""

from __future__ import annotations

TAIL = "在外实习注意安全！"


def summarize(records: list[dict]) -> dict:
    counted = [r for r in records if r.get("status") != "dropped"]
    # 公假（状态码 12）按正常到课计：计入实到，不计异常
    public = [r for r in counted if r.get("status") == "leave" and r.get("leaveCode") == 12]
    expected = len(counted)
    signed = sum(1 for r in counted if r["status"] == "signed")
    late = sum(1 for r in counted if r["status"] == "late")
    leave = sum(1 for r in counted if r["status"] == "leave" and r.get("leaveCode") != 12)
    absent = sum(1 for r in counted if r["status"] == "absent")
    present = signed + late + len(public)
    rate = 0 if expected == 0 else round(present / expected * 100, 1)
    return {"expected": expected, "present": present, "late": late,
            "leave": leave, "absent": absent, "abnormal": absent + leave + late,
            "rate": rate}


LEAVE_LABEL = {7: "病假", 8: "事假", 12: "公假"}

# 学习通签到状态码（以真实名单为准：韩军 status=8 对应事假）
# 0未签 / 1正常 / 2代签 / 5缺勤 / 7病假 / 8事假 / 9迟到 / 10早退 / 12公假
LEAVE_CODES = (7, 8, 12)
LATE_CODES = (9, 10)      # 迟到/早退：算到课，但计入异常要标记
PROXY_CODE = 2            # 代签：视为到课，不列异常


def records_from_attend(data: dict) -> list[dict]:
    """把 getAttendList 的已签/未签名单转成页面记录。"""
    rows: list[dict] = []
    for s in data.get("yiqianList") or []:
        code = s.get("status")
        ts = s.get("createtime")
        hhmm = None
        if ts:
            from datetime import datetime
            hhmm = datetime.fromtimestamp(ts / 1000).strftime("%H:%M")
        if code == PROXY_CODE:
            st, nt = "signed", "平台代签"
        elif code in LATE_CODES:
            st, nt = "late", "平台标记迟到/早退"
        else:
            st, nt = "signed", ""
        rows.append({
            "id": str(s.get("username") or ""),
            "name": s.get("name") or "",
            "status": st,
            "signCode": code,
            "leaveCode": None,
            "signedAt": hhmm,
            "source": "chaoxing",
            "note": nt,
        })
    for s in data.get("weiqianList") or []:
        code = s.get("status")
        if code in LEAVE_CODES:
            status, note = "leave", f"{LEAVE_LABEL.get(code, '请假')} · 状态码 {code}"
        elif code in LATE_CODES:
            # 老师在平台把未签到改成迟到/早退/代签后，记录仍留在 weiqianList，
            # 状态码 9/10/2 属于到课，不能再算未签到。
            status, note = "late", f"教师标记迟到/早退 · 状态码 {code}"
        elif code == 5:
            # 老师在平台明确标记「缺勤」，不能降级成「未签到」
            status, note = "absent", "教师标记缺勤 · 状态码 5"
        elif code == 0:
            status, note = "absent", "未签到"
        else:
            status, note = "absent", f"未签到 · 状态码 {code}"
        rows.append({
            "id": str(s.get("username") or ""),
            "name": s.get("name") or "",
            "status": status,
            "signCode": code,
            "leaveCode": code if status == "leave" else None,
            "signedAt": None,
            "source": "chaoxing" if status == "leave" else "chaoxing",
            "note": note,
        })
    return rows


EXCLUDED_STUDENTS = {"张琅"}  # 已退学，平台名单里仍会出现且不带学号


def normalize_records(records: list[dict], cls: str, people: dict[str, dict]) -> list[dict]:
    """清洗平台名单：剔除退学学生、按学号去重、无学号按姓名补学号。

    平台偶尔返回同一人两条（一条无学号），退学学生也会留在名单里，
    直接统计会让应到比花名册多 1～2 人，出勤率跟着失真。
    """
    by_name = {f"{v.get('cls')}|{v.get('name')}": k for k, v in (people or {}).items()}
    out: list[dict] = []
    seen: dict[str, dict] = {}
    rank = {"signed": 0, "late": 1, "leave": 2, "absent": 3}
    for r in records:
        name = r.get("name") or ""
        if name in EXCLUDED_STUDENTS:
            continue
        sid = r.get("id") or by_name.get(f"{cls}|{name}", "")
        r["id"] = sid
        if not sid:
            continue
        old = seen.get(sid)
        if old:
            if rank.get(r.get("status"), 0) > rank.get(old.get("status"), 0):
                seen[sid].update(r)
            continue
        seen[sid] = r
        out.append(r)
    return out


def group_leaves(records: list[dict]) -> list[dict]:
    """按请假类型（病/事/公）分组，供出勤汇报模板使用。"""
    buckets: dict[int, list[str]] = {}
    for r in records:
        if r.get("status") != "leave":
            continue
        code = r.get("leaveCode") or 12
        buckets.setdefault(code, []).append(r["name"])
    return [{"type": LEAVE_LABEL.get(c, "其他"), "names": n, "count": len(n)}
            for c, n in buckets.items()]


def build_report_phrase(records: list[dict], class_name: str, session: str, course: str) -> str:
    s = summarize(records)
    segs: list[str] = []
    for g in group_leaves(records):
        segs.append(f'{g["type"]}{g["count"]}人（{"、".join(g["names"])}）')
    absentees = [r["name"] for r in records if r["status"] == "absent"]
    if absentees:
        segs.append(f'旷课{len(absentees)}人（{"、".join(absentees)}）')
    lates = [r["name"] for r in records if r["status"] == "late"]
    if lates:
        segs.append(f'迟到{len(lates)}人（{"、".join(lates)}）')
    tail = f"，{'，'.join(segs)}" if segs else "，无异常"
    return f"{class_name}，{session}，《{course}》，应到{s['expected']}人，实到{s['present']}人{tail}。"


def band_of(students: int) -> dict:
    if 30 <= students <= 39:
        return {"label": "30–39 人", "coef": 0.90}
    if 40 <= students <= 49:
        return {"label": "40–49 人", "coef": 0.95}
    if 50 <= students <= 59:
        return {"label": "50–59 人", "coef": 1.00}
    return {"label": "不足 30 人" if students < 30 else "60 人以上",
            "coef": 0.90 if students < 30 else 1.00}


def level_of(score: float, total: float = 200) -> str:
    p = 0 if total <= 0 else score / total * 100
    if p >= 85:
        return "A"
    if p >= 70:
        return "B"
    if p >= 60:
        return "C"
    return "D"


def check_comment(text: str) -> dict:
    t = text.strip()
    length = len("".join(t.split()))
    has_tail = t.endswith(TAIL)
    return {"length": length, "inRange": 150 <= length <= 200,
            "hasTail": has_tail, "ok": has_tail and 150 <= length <= 200}
