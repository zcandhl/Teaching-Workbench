# -*- coding: utf-8 -*-
"""开课前自动建签到（普通签到，30 分钟）。

只对"此刻应开签"的大节动手：签到开始时间 = 上课前 25 分钟，
调度器在该时刻触发，误差窗口 ±10 分钟；该堂课同班同时间附近已有签到则跳过。
建签到走教师端网页同款接口 /v2/apis/sign/saveOrBegin（参数取自 createSign 页面），
标题沿用平台习惯「第N次课 签到」，N 由该班历史签到标题最大序号 +1 得到。
"""

from __future__ import annotations

import re
import time
from datetime import datetime, timedelta

import httpx

from app import current_classes
from app.config import PERIODS, SIGN_LEAD_MINUTES
from app.connectors import chaoxing
from app.routes import _lessons_from_chaoxing

SIGN_URL = "https://mobilelearn.chaoxing.com/v2/apis/sign/saveOrBegin"
CREATE_PAGE = (
    "https://mobilelearn.chaoxing.com/ketangfront/createSign?fid={fid}"
    "&courseId={course}&classId={cid}&cpi=0&fromtype=activeList&activeId="
)
SIGN_MINUTES = 30            # 普通签到时长 30 分钟
WINDOW_MINUTES = 10          # 触发误差窗口
NUM_RE = re.compile(r"第(\d+)次课")


def _sign_start(start_hhmm: str) -> str:
    dt = datetime.strptime(start_hhmm, "%H:%M") - timedelta(minutes=SIGN_LEAD_MINUTES)
    return dt.strftime("%H:%M")


def _scan(course_id, class_id, fid, sign_hhmm: str) -> tuple[bool, str, int, str]:
    """返回（本堂课是否已有签到, activeId, 历史最大课次, 备注）。"""
    acts, note = chaoxing.fetch_activities(course_id, class_id, fid)
    if acts is None:
        return True, "", 0, f"活动列表读取失败：{note}"   # 读不到就不冒险重复创建
    center = datetime.strptime(sign_hhmm, "%H:%M")
    lo = (center - timedelta(minutes=30)).time()
    hi = (center + timedelta(minutes=30)).time()
    today = datetime.now().date()
    max_n = 0
    for a in acts:
        for m in NUM_RE.finditer(str(a.get("name") or a.get("typeTitle") or "")):
            max_n = max(max_n, int(m.group(1)))
        if a.get("activeType") != 2:
            continue
        ts = a.get("createtime") or 0
        if not ts:
            continue
        dt = datetime.fromtimestamp(ts / 1000)
        if dt.date() == today and lo <= dt.time() <= hi:
            return True, str(a.get("activeId") or ""), max_n, ""
    return False, "", max_n, ""


def _begin(course_id: int, class_id: str, fid: int, title: str) -> tuple[bool, str]:
    cookie = chaoxing.load_cookie_header()
    if not cookie:
        return False, "cookie 缺失"
    data = {
        "now": 1,                          # 1=立即开始（0=仅保存不开始）
        "courseId": course_id,
        "otherId": 0,                      # 0=普通签到（2 会建成二维码签到，禁用）
        "title": title,
        "timeLong": SIGN_MINUTES * 60000,  # 毫秒
        "planId": 0,
        "activeId": 0,
        "classId": int(class_id),
        "isresult": 0,
        "isCourseware": 0,
        "ifphoto": 0,
        "ifrefreshewm": 0,
        "ewmRefreshTime": 0,
        "signCode": "",
        "classroomDataId": "",
        "picId": 0,
        "classroomPlanId": "",
        "pageNum": 0,
        "pageId": "",
        "ifOpenTimer": 0,
        "timerCron": "0,0,0,0,0,0,0",
        "dateCron": "08,00",
        "isTeachingCalendar": 0,
        "fromtype": "activeList",
        "ifopenAddress": 0,
        "locationText": "",
        "locationLatitude": "",
        "locationLongitude": "",
        "locationRange": "",
        "ifSkipWeek": 0,
        "validity_begintime": "",
        "validity_endtime": "",
        "disposable_publishtime": "",
        "ifSendToOtherClass": 0,
        "sendToOtherClassList": "",
        "onlyAttendForCurrentClass": 0,
        "fyktBigClassChatId": "",
        "isTeachingPlanLibrary": 0,
        "ifNeedVCode": 0,
        "lateMinute": 0,
        "openSignOutFlag": 0,
        "signOutRelativeTime": 0,
        "signOutAbsoluteTime": 0,
        "signOutDuration": 0,
        "fykbParas": "",
        "openCheckFaceFlag": 0,
        "openCheckWeChatFlag": 0,
        "knowledgePoints": "",
    }
    headers = {
        "User-Agent": chaoxing.UA,
        "Cookie": cookie,
        "Referer": CREATE_PAGE.format(fid=fid, course=course_id, cid=class_id),
        "Origin": "https://mobilelearn.chaoxing.com",
        "X-Requested-With": "XMLHttpRequest",
    }
    try:
        with httpx.Client(follow_redirects=True, timeout=20) as c:
            r = c.post(SIGN_URL, data=data, headers=headers)
    except Exception as e:
        return False, f"网络错误：{e}"
    if r.status_code != 200:
        return False, f"HTTP {r.status_code}"
    try:
        payload = r.json()
    except Exception:
        return False, f"返回非 JSON：{r.text[:60]}"
    if str(payload.get("result")) == "1":
        return True, str(payload.get("data") or "")
    return False, f"平台返回：{payload}"


def _read_other_id(cls: dict, active_id: str):
    """回读刚建的签到类型：otherId 0=普通签到，2=二维码，3=手势，4=位置。"""
    try:
        acts, _ = chaoxing.fetch_activities(cls["courseId"], cls["classId"], cls["fid"])
    except Exception:
        return None
    if not acts:
        return None
    for a in acts:
        if str(a.get("activeId") or "") == str(active_id):
            return a.get("otherId")
    return None


def _sign_points(it: dict) -> list[tuple[str, str]]:
    """把一条课拆成"要开签的大节"：普通两节一条只给 1 个点；1-8 节这类连排按
    1-2 / 3-4 / 5-6 / 7-8 各给 1 个点，避免整天只开一次签到。"""
    period = str(it.get("period") or "").split(" ")[0]          # "5-6 节 · 90 分钟" -> "5-6"
    try:
        begin = int(str(period).split("-")[0].replace("节", ""))
    except ValueError:
        begin = 0
    try:
        span = int(str(period).split("-")[1].replace("节", "")) - begin + 1
    except (ValueError, IndexError):
        span = 1
    if begin and span > 2:
        last = begin + span - 1
        points = []
        for b in (1, 3, 5, 7):
            if b < begin or b > last:
                continue
            if b + 1 > last:                 # 只剩单节，按单节点算
                points.append((PERIODS[b][0], f"{b}节"))
            else:
                points.append((PERIODS[b][0], f"{b}-{b + 1}节"))
        if points:
            return points
    start = (it.get("start") or "")[:5]
    return [(start, str(period))] if start else []


def create_for_now(dry: bool = False, now: datetime | None = None) -> tuple[bool, list[str]]:
    """给"此刻应开签"的大节建签到（幂等）。"""
    lessons, note = chaoxing.fetch_lessons()
    if lessons is None:
        return False, [f"课表读取失败：{note}"]
    today = now or datetime.now()
    items = _lessons_from_chaoxing(lessons, note)["items"]
    lines: list[str] = []
    ok = True
    for it in items:
        cls = current_classes.find(str(it["classId"]))
        if not cls:
            continue
        for start, period in _sign_points(it):
            if not start:
                continue
            sign_at = _sign_start(start)
            delta = abs((today - datetime.combine(today.date(),
                         datetime.strptime(sign_at, "%H:%M").time())).total_seconds()) / 60
            if delta > WINDOW_MINUTES:
                continue
            exists, aid, max_n, err = _scan(cls["courseId"], cls["classId"], cls["fid"], sign_at)
            if exists:
                lines.append(f"{cls['className']} {period} 已有签到（{aid or '—'}"
                             f"{'，' + err if err else ''}），跳过")
                continue
            title = f"第{max_n + 1}次课 签到"
            if dry:
                lines.append(f"{cls['className']} {period} 待创建《{title}》（签到 {sign_at} 开始）")
                continue
            good, info = _begin(cls["courseId"], cls["classId"], cls["fid"], title)
            ok = ok and good
            tail = ""
            if good:                               # 建完立刻回读，确认确实是普通签到（otherId=0）
                other = _read_other_id(cls, info)
                if other is None:
                    tail = "［类型未回读］"
                elif str(other) != "0":
                    tail = f"［类型异常 otherId={other}，非普通签到］"
            lines.append(
                f"{cls['className']} {period}《{title}》已发起（activeId {info}），"
                f"预计 {sign_at} 起 30 分钟结束{tail}"
                if good else f"{cls['className']} {period} 建签到失败：{info}"
            )
    if not lines:
        lines.append("此刻没有需要开签的大节")
    return ok, lines
