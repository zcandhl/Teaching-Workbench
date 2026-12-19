# -*- coding: utf-8 -*-
"""把「学号 - QQ邮箱」名单导入本地库（学生成绩预警邮件用）。

用法（在 services/api 目录下执行）：
    .venv\\Scripts\\python.exe ..\\..\\tools\\import_student_mail.py 邮箱名单.xlsx
    .venv\\Scripts\\python.exe ..\\..\\tools\\import_student_mail.py 邮箱名单.csv

名单要求：第一行是表头，至少包含一列「学号」（或「姓名」）和一列「邮箱」
（列名含 邮箱 / QQ / 邮件 任一关键字即可，大小写不限）。
支持 .xlsx（内置解析，不需要 openpyxl）与 .csv（逗号/分号/制表符均可）。
"""

from __future__ import annotations

import csv
import json
import re
import sys
import urllib.request
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

API = "http://127.0.0.1:8000/api/v1"
SID_KEYS = ("学号", "学生学号", "id", "sid")
NAME_KEYS = ("姓名", "学生姓名", "name")
MAIL_KEYS = ("邮箱", "qq", "邮件", "mail", "e-mail")


def norm(v) -> str:
    return re.sub(r"\s+", "", str(v or "")).strip()


def xlsx_rows(path: Path) -> list[list[str]]:
    """极简 xlsx 读取：共享字符串 + 第一张表，够用且不引第三方库。"""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall("m:si", ns):
                shared.append("".join(t.text or "" for t in si.iter(
                    "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")))
        sheet = "xl/worksheets/sheet1.xml"
        root = ET.fromstring(z.read(sheet))
    rows = []
    for row in root.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}row"):
        vals = []
        for cell in row:
            t = cell.get("t")
            v = cell.find("m:v", ns)
            text = ""
            if t == "s" and v is not None:
                text = shared[int(v.text)]
            elif t == "inlineStr":
                text = "".join(x.text or "" for x in cell.iter(
                    "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t"))
            elif v is not None:
                text = v.text or ""
            vals.append(text)
        rows.append(vals)
    return rows


def csv_rows(path: Path) -> list[list[str]]:
    raw = path.read_text(encoding="utf-8-sig", errors="ignore")
    sample = raw[:2000]
    delim = max([",", ";", "\t"], key=lambda d: sample.count(d))
    return [r for r in csv.reader(raw.splitlines(), delimiter=delim)]


def pick(header: list[str], keys: tuple[str, ...]) -> int:
    for i, h in enumerate(header):
        hl = norm(h).lower()
        if any(k.lower() in hl for k in keys):
            return i
    return -1


def build(rows: list[list[str]], known_names: dict[str, str]) -> list[dict]:
    header = [norm(c) for c in rows[0]]
    i_sid, i_name, i_mail = pick(header, SID_KEYS), pick(header, NAME_KEYS), pick(header, MAIL_KEYS)
    if i_mail < 0:
        raise SystemExit(f"没找到邮箱列，表头是：{header}")
    if i_sid < 0 and i_name < 0:
        raise SystemExit(f"没找到学号或姓名列，表头是：{header}")
    out, bad = [], 0
    for r in rows[1:]:
        r = list(r) + [""] * 4
        mail = norm(r[i_mail])
        if "@" not in mail:
            if mail:
                bad += 1
            continue
        sid = norm(r[i_sid]) if i_sid >= 0 else ""
        name = norm(r[i_name]) if i_name >= 0 else ""
        if not sid and name:
            sid = known_names.get(name, "")
        if not sid:
            bad += 1
            continue
        out.append({"sid": sid, "name": name, "email": mail})
    if bad:
        print(f"跳过无效行 {bad} 条（缺学号或邮箱格式不对）")
    return out


def post(rows: list[dict]) -> dict:
    body = json.dumps({"rows": rows, "source": "import", "action": "upsert"}, ensure_ascii=False).encode()
    req = urllib.request.Request(API + "/notify/contacts", data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    p = Path(sys.argv[1])
    if not p.exists():
        raise SystemExit(f"文件不存在：{p}")

    # 已知姓名→学号（名单只有姓名时用来对齐），直接读本地库，避免额外接口依赖
    known = {}
    db = Path(__file__).resolve().parent.parent / "data" / "workbench.db"
    if db.exists():
        import sqlite3
        conn = sqlite3.connect(db)
        for name, sid in conn.execute("SELECT name, student_no FROM summary_student"):
            if name:
                known.setdefault(norm(name), norm(sid))
        conn.close()

    raw = xlsx_rows(p) if p.suffix.lower() == ".xlsx" else csv_rows(p)
    if not raw:
        raise SystemExit("文件是空的")
    rows = build(raw, known)
    print(f"解析到有效邮箱 {len(rows)} 条，示例：{rows[:3]}")
    res = post(rows)
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
