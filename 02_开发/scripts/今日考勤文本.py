# -*- coding: utf-8 -*-
"""只读：把飞书「考勤场次表」「考勤异常表」里今天的记录整理成一句话考勤文本。
用法：python scripts\今日考勤文本.py
不做任何写入。
"""
import os
import sys
import datetime

API = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "services", "api")
ROOT = os.path.dirname(os.path.dirname(API))
sys.path.insert(0, API)
os.chdir(API)

from app.connectors import lark  # noqa: E402

DB = os.path.join(ROOT, "data", "workbench.db")

SESSION_TABLE = "YOUR_TABLE_ID"
BAD_TABLE = "YOUR_TABLE_ID"
COURSE = "路由交换技术"


def _today():
    return datetime.date.today().isoformat()


def _text(v):
    if isinstance(v, list):
        return "、".join(str(x) for x in v)
    return "" if v is None else str(v)


def _norm_class(name):
    """计网25级01班 与 25级计网01班 归一化到同一键。"""
    return (name or "").replace("25级", "").replace(" ", "")


def _gongjia_map(today):
    """从本地库读公假（状态码 12）人员，按「班级+节次」分开记，表内公假计到课但不计入实际到课。"""
    import sqlite3
    import json
    want = {today, today[5:]}
    out = {}
    try:
        conn = sqlite3.connect("file:%s?mode=ro" % DB, uri=True)
        rows = conn.execute(
            "select s.class_name, s.payload, r.name, r.payload from attendance_rec r "
            "join session s on s.id = r.session_id where s.date in (?, ?)",
            tuple(want)).fetchall()
        conn.close()
    except Exception:
        return out
    for cls, spayload, name, payload in rows:
        try:
            sp = json.loads(spayload or "{}")
        except Exception:
            sp = {}
        try:
            p = json.loads(payload or "{}")
        except Exception:
            p = {}
        period = (sp.get("session") or "").strip()
        if not period or not name:
            continue
        if p.get("signCode") == 12 or p.get("leaveCode") == 12 or "公假" in str(p.get("note") or ""):
            bucket = out.setdefault((_norm_class(cls), period), [])
            if name not in bucket:
                bucket.append(name)
    return out


def main():
    today = _today()
    s, msg_s = lark.list_records(SESSION_TABLE)
    b, msg_b = lark.list_records(BAD_TABLE)
    if not s:
        print("读取飞书考勤场次表失败：%s" % msg_s)
        return 2
    if not b:
        print("读取飞书考勤异常表失败：%s" % msg_b)
        return 2

    sf = s["fields"]
    si = {n: i for i, n in enumerate(sf)}
    sessions = []
    for row in s["rows"]:
        d = _text(row[si["日期"]])[:10] if "日期" in si else ""
        if d != today:
            continue
        sessions.append({
            "班级": _text(row[si.get("班级", 0)]),
            "节次": _text(row[si.get("节次", 0)]),
            "课程": _text(row[si["课程"]]) if "课程" in si else "",
            "应到": row[si.get("应到人数", 0)] if "应到人数" in si else "",
            "实到": row[si.get("实到人数", 0)] if "实到人数" in si else "",
            "异常": row[si.get("异常人数", 0)] if "异常人数" in si else "",
        })

    bf = b["fields"]
    bi = {n: i for i, n in enumerate(bf)}
    bads = {}
    for row in b["rows"]:
        d = _text(row[bi["考勤日期"]])[:10] if "考勤日期" in bi else ""
        if d != today:
            continue
        ps = _text(row[bi.get("节次", 0)])
        bads.setdefault(ps, []).append({
            "姓名": _text(row[bi.get("姓名", 0)]),
            "状态": _text(row[bi.get("考勤状态", 0)]),
            "学号": _text(row[bi.get("学号", 0)]),
        })

    if not sessions:
        print("%s 今天没有考勤场次记录（当天无课或尚未采集）。" % today)
        return 0

    sessions.sort(key=lambda x: x["节次"])
    gj_map = _gongjia_map(today)
    lines = []
    for it in sessions:
        gj = gj_map.get((_norm_class(it["班级"]), it["节次"]), [])
        try:
            present = int(it["实到"]) - len(gj)
        except Exception:
            present = it["实到"]
        parts = []
        if gj:
            parts.append("公假%d人（%s）" % (len(gj), "、".join(gj)))
        for st in ("病假", "事假", "缺勤", "未签到", "迟到", "早退"):
            names = [x["姓名"] for x in bads.get(it["节次"], []) if x["状态"] == st]
            if names:
                parts.append("%s%d人（%s）" % (st, len(names), "、".join(names)))
        if parts:
            lines.append("%s，%s，《%s》，应到%s人，实到%s人，%s。"
                         % (it["班级"], it["节次"], it["课程"] or COURSE, it["应到"], present,
                            "，".join(parts)))
        else:
            lines.append("%s，%s，《%s》，应到%s人，实到%s人。"
                         % (it["班级"], it["节次"], it["课程"] or COURSE, it["应到"], present))
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
