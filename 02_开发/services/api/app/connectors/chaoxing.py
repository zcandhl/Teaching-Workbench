# -*- coding: utf-8 -*-
"""学习通只读连接器。

只做三件事：校验登录态、读课表、读签到名单。
登录态失效时一律返回 (None, 原因)，由上层降级到缓存或模拟数据，绝不重试登录。
"""

from __future__ import annotations

import json
import time
from datetime import datetime
from typing import Any

import httpx

from app.config import CHAOXING_STATE

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
LESSON_API = "https://kb.chaoxing.com/pc/curriculum/getMyLessons?curTime={ts}"
ACTS_API = (
    "https://mobilelearn.chaoxing.com/v2/apis/active/pcActivelist"
    "?courseId={course}&classId={cid}&fid={fid}&page=1&pageSize=50"
)
ATT_API = (
    "https://mobilelearn.chaoxing.com/widget/sign/pcTeaSignController/getAttendList"
    "?activeId={aid}&appType=15&classId={cid}&courseId={course}&fid={fid}"
)


def load_cookie_header() -> str | None:
    if not CHAOXING_STATE.exists():
        return None
    try:
        data = json.loads(CHAOXING_STATE.read_text(encoding="utf-8"))
    except Exception:
        return None
    cookies = data.get("cookies") or []
    if not cookies:
        return None
    return "; ".join(f'{c["name"]}={c["value"]}' for c in cookies)


def _get(url: str, referer: str) -> tuple[int, str]:
    cookie = load_cookie_header()
    if not cookie:
        return 0, "cookie_missing"
    headers = {"User-Agent": UA, "Cookie": cookie, "Referer": referer,
               "Accept": "application/json, text/plain, */*"}
    try:
        with httpx.Client(follow_redirects=False, timeout=20) as c:
            r = c.get(url, headers=headers)
            return r.status_code, r.text
    except Exception as e:  # 网络问题不重试，交给上层降级
        return 0, f"network_error: {e}"


def check_login() -> dict[str, Any]:
    if not load_cookie_header():
        return {"ok": False, "detail": "本地未找到学习通登录态文件", "level": "bad"}
    # 教师账号的 i.chaoxing.com 首页本来就会 302，不能用它判断；
    # 改为直接探课表接口：能拿到 JSON 且 ret=1 才算登录态有效。
    ts = int(time.time() * 1000)
    status, body = _get(LESSON_API.format(ts=ts), "https://kb.chaoxing.com/")
    if status != 200:
        return {"ok": False, "detail": f"课表接口 HTTP {status}", "level": "warn"}
    try:
        payload = json.loads(body)
    except Exception:
        return {"ok": False, "detail": "登录态已过期，需重新扫码", "level": "bad"}
    if str(payload.get("ret")) == "1" or (payload.get("data") or {}).get("lessonArray") is not None:
        return {"ok": True, "detail": "已连接（课表可读）", "level": "ok"}
    return {"ok": False, "detail": "登录态已过期，需重新扫码", "level": "bad"}


def fetch_lessons() -> tuple[list[dict] | None, str]:
    """返回整学期课表条目（含 day / 第几节 / 周次），过滤交给上层。"""
    ts = int(time.time() * 1000)
    status, body = _get(LESSON_API.format(ts=ts), "https://kb.chaoxing.com/")
    if status != 200:
        return None, f"课表接口返回 HTTP {status}"
    try:
        payload = json.loads(body)
        items = (payload.get("data") or {}).get("lessonArray")
    except Exception:
        return None, "课表返回不是 JSON，通常意味着登录态失效"
    if items is None:
        return None, "课表返回无 lessonArray"

    lessons: list[dict] = []
    for it in items:
        lessons.append({
            "className": it.get("className"),
            "classId": str(it.get("classId") or ""),
            "courseId": it.get("courseId"),
            "fid": it.get("fid"),
            "day": it.get("day"),              # 形如 11-27
            "dayOfWeek": it.get("dayOfWeek"),  # 1=周一
            "weeks": str(it.get("weeks") or ""),  # 形如 13 或 1,3,5
            "beginNumber": it.get("beginNumber"),
            "length": it.get("length"),
            "room": it.get("location") or it.get("lessonConfigLocation") or "",
            "courseName": it.get("name") or it.get("displayCourseName") or "",
            "raw": it,
        })
    return lessons, "ok"


def fetch_activities(course_id: int, class_id: str, fid: int) -> tuple[list[dict] | None, str]:
    url = ACTS_API.format(course=course_id, cid=class_id, fid=fid)
    status, body = _get(url, "https://mobilelearn.chaoxing.com/")
    if status != 200:
        return None, f"活动列表返回 HTTP {status}"
    try:
        data = (json.loads(body).get("data") or {})
        return (data.get("activeList") or []), "ok"
    except Exception:
        return None, "活动列表返回不是 JSON"


def fetch_attend_list(active_id: str, class_id: str, course_id: int,
                      fid: int) -> tuple[dict | None, str]:
    """签到名单：data.yiqianList=已签、data.weiqianList=未签（含请假状态码）。"""
    url = ATT_API.format(aid=active_id, cid=class_id, course=course_id, fid=fid)
    status, body = _get(url, "https://mobilelearn.chaoxing.com/")
    if status != 200:
        return None, f"签到名单返回 HTTP {status}"
    try:
        payload = json.loads(body)
    except Exception:
        return None, "签到名单返回不是 JSON"
    data = payload.get("data")
    if not isinstance(data, dict):
        return None, "签到名单无 data 字段（登录态可能失效）"
    return data, "ok"
