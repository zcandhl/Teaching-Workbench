# -*- coding: utf-8 -*-
"""把已批阅的 7 篇周志补录进 xyb_review（真实评语与真实时间，非演示数据）。"""
import json
import sqlite3
from datetime import datetime
from pathlib import Path

DATA = Path(r"E:\doubao-workback\个人工作台\02_开发\data")
DB = Path(r"E:\doubao-workback\个人工作台\02_开发\data\workbench.db")

def load(name):
    p = DATA / name
    if not p.exists():
        return {}
    items = json.loads(p.read_text(encoding="utf-8"))
    if isinstance(items, dict):
        items = [items]
    return {str(x.get("sid")): x for x in items}

cmt = {}
for f in ["regrade_batch1.json", "regrade_batch2.json", "regrade_batch3.json",
          "regrade_batch4.json", "regrade_wjb.json"]:
    cmt.update(load(f))
hky = (DATA / "hky_comment.txt")
if hky.exists():
    cmt["202412126"] = {"sid": "202412126", "score": 82,
                        "comment": hky.read_text(encoding="utf-8").replace("\ufeff", "").strip()}

REAL = [
    ("202412138", "雷青亮", "第一周实习周志", "2026-12-10 23:39:18"),
    ("202412135", "朱程林", "计算机网络学习心得", "2026-12-10 23:39:32"),
    ("202412134", "朱程彬", "实习第一周工作总结", "2026-12-10 23:42:26"),
    ("202412127", "吴建波", "实习周记", "2026-12-10 23:58:03"),
    ("202412124", "邓俊琦", "入职前准备与试岗第一周", "2026-12-11 00:05:38"),
    ("202412116", "胡凯杰", "实习周报", "2026-12-11 00:05:57"),
    ("202412126", "黄开远", "第一次周日志", "2026-12-11 00:14:54"),
]

c = sqlite3.connect(DB)
done = 0
for sid, name, title, at in REAL:
    row = cmt.get(sid) or {}
    comment = (row.get("comment") or "").strip()
    score = row.get("score") or 85
    if not comment:
        print("skip(no comment)", sid)
        continue
    if c.execute("select 1 from xyb_review where sid=? and title=?", (sid, title)).fetchone():
        print("exists", sid)
        continue
    ts = datetime.strptime(at, "%Y-%m-%d %H:%M:%S").timestamp()
    c.execute(
        "INSERT INTO xyb_review(sid,name,title,plan,score,comment,mode,ok,err,source,at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (sid, name, title, "计算机网络技术专业岗位实习", score, comment, "again", 1, "", "manual", ts),
    )
    done += 1
c.commit()
print("inserted", done, "total", c.execute("select count(*) from xyb_review").fetchone()[0])