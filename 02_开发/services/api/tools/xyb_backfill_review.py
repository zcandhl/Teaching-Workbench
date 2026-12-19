# 补记账：把本次脚本直连写回的批阅补入 xyb_review 台账（source=batch）
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import store  # noqa: E402

ITEMS = [
    ("202412139", "杨梓", "第2周周志", 86),
    ("202412123", "王毅", "实习第二周", 88),
]
CMT_DIR = Path(r"E:\doubao-workback\个人工作台\02_开发\data\xyb_comments\20261219")

out = []
for sid, name, title, score in ITEMS:
    f = CMT_DIR / f"{sid}.txt"
    comment = f.read_text(encoding="utf-8").strip()
    rid = store.add_xyb_review({
        "sid": sid, "name": name, "title": title,
        "plan": "计算机网络技术专业岗位实习",
        "score": score, "comment": comment, "mode": "first",
        "ok": True, "err": "", "source": "batch",
    })
    out.append({"sid": sid, "id": rid, "len": len(comment)})

print(json.dumps({"ok": True, "items": out}, ensure_ascii=False))
