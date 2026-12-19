# -*- coding: utf-8 -*-
"""排查用：打印学习通课表原始结构，帮助确定字段映射。"""
import json
import sys

sys.path.insert(0, ".")
from app.connectors.chaoxing import _get  # noqa: E402

status, body = _get("https://kb.chaoxing.com/pc/curriculum/getMyLessons?curTime=1", "https://kb.chaoxing.com/")
print("status", status)
data = json.loads(body)
items = data["data"]["lessonArray"]
print("count", len(items))
for it in items:
    print(it["day"], "周" + str(it["dayOfWeek"]), "第", it["beginNumber"], "节", "len",
          it["length"], "周次", it["weeks"], "|", it["className"], "|", it["location"],
          "|", it.get("courseNoteCid"), it.get("displayCourseName"))
print("--- data 顶层 keys ---", list(data["data"].keys()))
