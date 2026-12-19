# -*- coding: utf-8 -*-
"""判断当前时刻是否刚有课下课（课表数据来自本地库 lesson 表）。

用法：python class_now.py <db路径> [容忍分钟数]
输出：1 = 刚下课（可以同步）；0 = 没有课 / 不在课后窗口
"""
import datetime
import json
import sqlite3
import sys


def main() -> int:
    db = sys.argv[1]
    win = int(sys.argv[2]) if len(sys.argv) > 2 else 45
    now = datetime.datetime.now()
    today = now.strftime("%Y-%m-%d")
    hit = []
    try:
        conn = sqlite3.connect(db)
        for (pj,) in conn.execute(
                "select payload from lesson where date = ?", (today,)):
            try:
                p = json.loads(pj)
            except Exception:
                continue
            end = (p.get("end") or "").strip()
            if not end:
                continue
            try:
                e = datetime.datetime.strptime(today + " " + end, "%Y-%m-%d %H:%M")
            except Exception:
                continue
            mins = (now - e).total_seconds() / 60.0
            # 课后 0~win 分钟视为窗口；-5 容忍课表时间略提前
            if win >= mins >= -5:
                hit.append(f"{p.get('className')}/{p.get('course')}/{end}")
    except Exception:
        print(0)
        return 0
    if hit:
        print("1")
        for h in hit:
            print("HIT " + h)
    else:
        print("0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
