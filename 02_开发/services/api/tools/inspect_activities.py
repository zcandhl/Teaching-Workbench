# -*- coding: utf-8 -*-
"""排查用：打印签到活动列表 + 某个活动的名单原始结构。"""
import json
import sys
import time
from datetime import datetime

sys.path.insert(0, ".")
from app.config import FALLBACK_CLASSES  # noqa: E402
from app.connectors.chaoxing import _get  # noqa: E402

ACTS = ("https://mobilelearn.chaoxing.com/v2/apis/active/pcActivelist"
        "?courseId={course}&classId={cid}&fid={fid}&page=1&pageSize=50")
ATT = ("https://mobilelearn.chaoxing.com/widget/sign/pcTeaSignController/getAttendList"
       "?activeId={aid}&appType=15&classId={cid}&courseId={course}&fid={fid}")

for c in FALLBACK_CLASSES:
    st, body = _get(ACTS.format(course=c["courseId"], cid=c["classId"], fid=c["fid"]),
                    "https://mobilelearn.chaoxing.com/")
    print("==", c["className"], "status", st)
    if st != 200:
        print(body[:200])
        continue
    d = json.loads(body).get("data") or {}
    al = d.get("activeList") or []
    print("活动数", len(al))
    for a in al[:12]:
        ct = a.get("createtime") or 0
        print("  ", datetime.fromtimestamp(ct / 1000).strftime("%m-%d %H:%M"),
              "type", a.get("activeType"), a.get("typeTitle"),
              "aid", a.get("activeId"), "|", (a.get("name") or "")[:24])
    time.sleep(1)

# 取第一个班最近一个签到活动，看名单结构
c = FALLBACK_CLASSES[0]
st, body = _get(ACTS.format(course=c["courseId"], cid=c["classId"], fid=c["fid"]),
                "https://mobilelearn.chaoxing.com/")
al = [a for a in (json.loads(body).get("data") or {}).get("activeList") or []
      if a.get("activeType") == 2]
if al:
    a = al[0]
    time.sleep(1)
    st2, b2 = _get(ATT.format(aid=a.get("activeId"), cid=c["classId"],
                              course=c["courseId"], fid=c["fid"]),
                   "https://mobilelearn.chaoxing.com/")
    print("名单 status", st2)
    d2 = json.loads(b2).get("data") or {}
    print("keys", list(d2.keys()))
    yq = d2.get("yiqianList") or []
    wq = d2.get("weiqianList") or []
    print("已签", len(yq), "未签", len(wq))
    if yq:
        print("样例", json.dumps(yq[0], ensure_ascii=False)[:400])
