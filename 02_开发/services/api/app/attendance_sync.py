# -*- coding: utf-8 -*-
"""考勤校验同步：把学习通当前签到状态整体重算，覆盖写入飞书两张考勤表。

与 collect 的区别：collect 只处理“今天正在进行的场次”，这里按日期范围把
已结束的场次也重新读一遍，专门兜住老师课后补录的请假/改状态，保证飞书与
学习通一致。写入走 lark.push_attendance，本身幂等：场次按「日期 班级 节次」
对齐，异常按「学号+日期+节次」增删改，重复执行不会产生重复记录。
"""

from __future__ import annotations

import json
import time
from datetime import date, timedelta

from app import current_classes, store
from app.connectors import chaoxing, lark
from app.domain import normalize_records, records_from_attend, summarize

FID = 40106
ACTS = ("https://mobilelearn.chaoxing.com/v2/apis/active/pcActivelist"
        "?courseId={course}&classId={cid}&fid={fid}&page={p}&pageSize=50")
NAME_FIX = {"25级计网60班": "计网25级60班", "25级计网01班": "计网25级01班",
            "25级计网02班": "计网25级02班", "25级计应01班": "计应25级01班"}  # config 班名 → 飞书班名


def _period_of(hhmm: str) -> str:
    h = int(hhmm[:2])
    if h < 9:
        return "1-2节"
    if h < 13:
        return "3-4节"
    if h < 15:
        return "5-6节"
    if h < 18:
        return "7-8节"
    return "9-10节"


def _feishu_class(name: str) -> str:
    return NAME_FIX.get(name, name)


def _list_activities(cid: str, course_id) -> tuple[list[dict], str]:
    """翻页取某班全部活动，失败重试两次；返回活动列表和错误原因。"""
    out: list[dict] = []
    p = 1
    for attempt in range(3):
        try:
            st, body = chaoxing._get(ACTS.format(course=course_id, cid=cid, fid=FID, p=p),
                                     "https://mobilelearn.chaoxing.com/")
        except Exception as e:
            return [], f"活动列表异常：{e}"
        if st != 200:
            if attempt < 2:
                time.sleep(2)
                continue
            return out, f"活动列表 HTTP {st}"
        al = (json.loads(body).get("data") or {}).get("activeList") or []
        out += al
        if len(al) < 50:
            return out, "ok"
        p += 1
        time.sleep(0.3)
    return out, "ok"


def _collect_sessions(days: int | None = None) -> tuple[dict, list[str]]:
    """枚举签到场次；key=(日期, 飞书班名, 节次)，value=(activeId, classId, courseId, 课程)。"""
    floor = (date.today() - timedelta(days=days - 1)).isoformat() if days else ""
    sessions: dict[tuple[str, str, str], tuple[str, str, object, str]] = {}
    errs: list[str] = []
    for c in current_classes.classes():
        acts, note = _list_activities(str(c["classId"]), c["courseId"])
        if not acts and note != "ok":
            errs.append(f"{c['className']}：{note}")
            continue
        for a in acts:
            if a.get("activeType") != 2:
                continue
            start = a.get("startTime") or ""
            d = start[:10]
            if floor and d < floor:
                continue
            key = (d, _feishu_class(c["className"]), _period_of(start[11:16]))
            sessions[key] = (str(a.get("activeId")), str(c["classId"]),
                             c["courseId"], c.get("course") or "")
    return sessions, errs


def integrity(fix: bool = True) -> tuple[bool, str]:
    """考勤表自检：公假不得进异常表；每场「异常人数」必须等于异常行数。

    公假按正常到课计，一旦被写进异常表，出勤得分公式就会按「应到-异常」扣分，
    学生成绩直接出错。这里做兜底：发现公假行就删掉，并核对逐场一致性。
    """
    bad, note, _ = lark._rows_with_id(lark.T_ATT_BAD, force=True)
    sess, n2, _ = lark._rows_with_id(lark.T_ATT_SESS, force=True)
    if bad is None or sess is None:
        return False, f"自检失败：{note or n2}"
    publ = [r for r in bad if "公假" in lark._text(r.get("考勤状态"))]
    removed = 0
    if publ and fix:
        for r in publ:
            out, _ = lark._run(["+record-delete", "--base-token", lark.BASE_TOKEN,
                                "--table-id", lark.T_ATT_BAD, "--record-id", r["_id"], "--yes"])
            if out is not None:
                removed += 1
    cnt: dict[tuple[str, str, str], int] = {}
    for r in bad:
        if "公假" in lark._text(r.get("考勤状态")):
            continue
        k = (lark._d10(r.get("考勤日期")), lark._text(r.get("班级")), lark._text(r.get("节次")))
        cnt[k] = cnt.get(k, 0) + 1
    mism = 0
    for r in sess:
        k = (lark._d10(r.get("日期")), lark._text(r.get("班级")), lark._text(r.get("节次")))
        if cnt.get(k, 0) != int(lark._text(r.get("异常人数")) or 0):
            mism += 1
    ok = (len(publ) - removed) == 0 and mism == 0
    msg = f"自检：公假异常行 {len(publ)} 条" + (f"（已清 {removed} 条）" if removed else "") \
          + f"；异常人数与异常表不一致 {mism} 场"
    return ok, msg


def sync(days: int | None = 3) -> tuple[bool, list[str]]:
    """把最近 days 天（None=全部）的签到场次按学习通现状重写飞书考勤表。"""
    sessions, errs = _collect_sessions(days)
    if not sessions:
        return False, [*(f"读取失败：{e}" for e in errs), "没有可核对的签到场次"]
    people = lark.roster()
    stat = {"same": 0, "changed": 0, "failed": 0}
    lines: list[str] = []
    fails: list[str] = list(errs)

    with lark._push_lock():
        def process(key) -> bool:
            d, cls, ps = key
            aid, cid, course_id, course = sessions[key]
            data, n1 = chaoxing.fetch_attend_list(aid, cid, course_id, FID)
            if not data:
                time.sleep(1.5)
                data, n1 = chaoxing.fetch_attend_list(aid, cid, course_id, FID)
            if not data:
                fails.append(f"{d} {cls} {ps} 名单读取失败：{n1}")
                return False
            recs = normalize_records(records_from_attend(data), cls, people)
            s = summarize(recs)
            exp, got = s["expected"], s["present"]
            exc = s.get("abnormal", s["absent"] + s["leave"])
            ok, msg = lark._push_attendance(d, cls, recs, exp, got, exc, ps, course)
            if not ok:
                fails.append(f"{d} {cls} {ps} {msg}")
                return False
            if msg == "场次无变化":
                stat["same"] += 1
            else:
                stat["changed"] += 1
                lines.append(f"{d} {cls} {ps}：应到{exp} 实到{got} 异常{exc}（{msg}）")
            return True

        failed_keys = []
        for key in sorted(sessions):
            if not process(key):
                stat["failed"] += 1
                failed_keys.append(key)
            time.sleep(0.3)

        if failed_keys:   # 飞书偶发限流/超时，隔 10 秒统一补跑一次
            time.sleep(10)
            for key in failed_keys:
                if process(key):
                    stat["failed"] -= 1
                    fails[:] = [f for f in fails if not f.startswith(f"{key[0]} {key[1]} {key[2]} ")]
                time.sleep(0.5)

    summary = (f"核对 {len(sessions)} 场：有变化 {stat['changed']}、与飞书一致 {stat['same']}")
    if stat["failed"]:
        summary += f"；失败 {stat['failed']} 条"
    good, imsg = integrity()
    summary += f"｜{imsg}"
    stat["failed"] += 0 if good else 1
    store.log("attendance", "verify", stat["changed"], good and stat["failed"] == 0, summary[:400])
    return good and stat["failed"] == 0, [summary, *lines, *(f"失败：{f}" for f in fails)]


def sync_all() -> tuple[bool, list[str]]:
    return sync(days=None)
