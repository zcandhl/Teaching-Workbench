# -*- coding: utf-8 -*-
"""排查用：看未签名单里请假学生的 status 口径。"""
import json
import sys

sys.path.insert(0, ".")
from app.connectors.chaoxing import _get  # noqa: E402

ATT = ("https://mobilelearn.chaoxing.com/widget/sign/pcTeaSignController/getAttendList"
       "?activeId=5000183934489&appType=15&classId=153579250&courseId=266674396&fid=40106")
st, body = _get(ATT, "https://mobilelearn.chaoxing.com/")
d = json.loads(body).get("data") or {}
print("yiqian", len(d.get("yiqianList") or []), "weiqian", len(d.get("weiqianList") or []),
      "signRate", d.get("signRate"), "leaveClassCount", d.get("leaveClassCount"))
for s in d.get("weiqianList") or []:
    print("未签:", s.get("name"), s.get("username"), "status", s.get("status"))
print("--- 已签状态分布 ---")
from collections import Counter
print(Counter(str(s.get("status")) for s in (d.get("yiqianList") or [])))
yq = d.get("yiqianList") or []
print("首个已签完整:", json.dumps({k: yq[0].get(k) for k in ("name","username","status","createtime","updatetime","signTime","appType")}, ensure_ascii=False))
