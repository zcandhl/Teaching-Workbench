# -*- coding: utf-8 -*-
"""一次性迁移：把本地库里的班名从「25级计网01班」改成飞书写法「计网25级01班」。"""
import re
import sqlite3
import sys
from pathlib import Path

DB = Path(__file__).resolve().parents[1] / "data" / "workbench.db"
TABLES = ["session", "score_student", "score_item", "score_task",
          "summary_student", "classroom_rec"]


def norm(name: str) -> str:
    s = (name or "").strip().replace(" ", "")
    m = re.match(r"^(\d+级)(计[网应])(.+)$", s)
    return f"{m.group(2)}{m.group(1)}{m.group(3)}" if m else s


conn = sqlite3.connect(DB)
changed = 0
for t in TABLES:
    names = [r[0] for r in conn.execute(f"SELECT DISTINCT class_name FROM {t}").fetchall()]
    for old in names:
        new = norm(old)
        if new != old:
            conn.execute(f"UPDATE {t} SET class_name=? WHERE class_name=?", (new, old))
            print(f"{t}: {old} -> {new}")
            changed += 1
conn.commit()
print("done, changed", changed)
