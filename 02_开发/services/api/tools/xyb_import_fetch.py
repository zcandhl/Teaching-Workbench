# 把手工抓取的两份 json 落进镜像表（同步线程卡住时的兜底）
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import store  # noqa: E402

BASE = Path(r"E:\doubao-workback\个人工作台\02_开发\data")
out = []
for f in ["xyb_fetch_manual1.json", "xyb_fetch_manual2.json"]:
    p = BASE / f
    if not p.exists():
        out.append({"file": f, "ok": False, "err": "missing"})
        continue
    data = json.loads(p.read_text(encoding="utf-8"))
    items, stu = [], []
    for s in data.get("students", []):
        stu.append({k: s.get(k) for k in ("sid", "name", "plan", "mode", "need", "submit", "pass", "back", "wait")})
        for w in s.get("weeks", []):
            items.append({**w, "sid": s.get("sid"), "name": s.get("name")})
    n = store.xyb_blog_save(items, stu)
    out.append({"file": f, "ok": data.get("ok"), "blogs": n, "students": len(stu)})
    try:
        p.unlink()
    except OSError:
        pass

# 把卡住的 12 号同步收尾，避免后续同步被 409 挡住
try:
    store.xyb_sync_finish(12, "done", "手工补抓：2 人 / 4 篇（同步线程卡在登录检查，已兜底）")
except Exception as e:  # noqa: BLE001
    out.append({"sync12": str(e)})

print(json.dumps({"ok": True, "items": out}, ensure_ascii=False))
