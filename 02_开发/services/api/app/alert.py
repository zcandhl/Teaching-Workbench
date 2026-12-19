# -*- coding: utf-8 -*-
"""学生成绩预警邮件（P2）。

口径与教师端「数据分析 · 学情预警」完全一致：
  综合总分 < 60、实操均分 < 60、出勤得分 < 60、项目完成度 < 15%、考勤异常（缺勤+迟到）≥ 3 次。
发送规则：
  1. 只发本人数据，不含排名、不含其他同学任何信息；
  2. 每晚定时跑一次，只发「新出现」的预警，同一学生同一原因 7 天内不重复；
  3. 学生没有登记邮箱就跳过，不猜测、不猜地址；
  4. 每次发送结果落 notify_log，失败原因留档。

SMTP 配置放在 services/api/notify.env（key=value），不写进代码：
  SMTP_HOST=smtp.qq.com
  SMTP_PORT=465
  SMTP_USER=你的QQ邮箱
  SMTP_PASS=授权码（不是登录密码）
  SMTP_FROM=你的QQ邮箱
  ALERT_HOUR=20
"""

from __future__ import annotations

import os
import smtplib
import ssl
import time
from datetime import datetime
from email.header import Header
from email.mime.text import MIMEText
from email.utils import formataddr, formatdate
from pathlib import Path

from app import store
from app.config import SERVICE_DIR

ENV_PATH = SERVICE_DIR / "notify.env"
CACHE: dict | None = None

RULES = {
    "total": {"label": "综合不及格", "level": "fail"},
    "practice": {"label": "实操不及格", "level": "fail"},
    "attendance": {"label": "出勤得分偏低", "level": "fail"},
    "project": {"label": "项目完成严重滞后", "level": "warn"},
    "absence": {"label": "考勤异常偏多", "level": "warn"},
}

ADVICE = {
    "total": "综合分由出勤、实操、项目三块合成，先补最短的那一块提分最快",
    "practice": "先把已布置但未提交的实操任务补交，实操均分按已录任务计算",
    "attendance": "出勤得分按签到与请假记录计算，缺勤和迟到都会扣分，下次课记得按时签到",
    "project": "项目完成度按已录任务比例计分，缺一项就少一截，建议本周内补齐 2–3 项",
    "absence": "本学期已有多次缺勤或迟到，请及时补请假手续，否则会继续影响出勤得分",
}


def conf() -> dict:
    """读 notify.env + 环境变量，环境变量优先。"""
    global CACHE
    if CACHE is not None:
        return CACHE
    vals = {"SMTP_HOST": "smtp.qq.com", "SMTP_PORT": "465", "SMTP_USER": "", "SMTP_PASS": "",
            "SMTP_FROM": "", "ALERT_HOUR": "20", "ALERT_MINUTE": "0", "DEDUPE_DAYS": "7"}
    if Path(ENV_PATH).exists():
        for line in Path(ENV_PATH).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            vals[k.strip()] = v.strip().strip('"').strip("'")
    for k in list(vals):
        if os.getenv(k):
            vals[k] = os.environ[k]
    vals["ready"] = bool(vals["SMTP_USER"] and vals["SMTP_PASS"])
    CACHE = vals
    return vals


def reset_conf() -> None:
    """改了 notify.env 之后让后端热加载（供接口调用）。"""
    global CACHE
    CACHE = None


def rules_of(row: dict, abnormal: dict) -> list[dict]:
    """单个学生的预警列表；与教师端分析页同一套阈值。"""
    out = []
    total, practice, attend = row.get("total"), row.get("practice"), row.get("attendance")
    done = row.get("project_done")
    if total is not None and total < 60:
        out.append({"code": "total", "label": RULES["total"]["label"], "level": "fail",
                    "hint": f"当前 {total:.2f} 分，距及格线还差 {60 - total:.2f} 分"})
    if practice is not None and practice < 60:
        out.append({"code": "practice", "label": RULES["practice"]["label"], "level": "fail",
                    "hint": f"实操均分 {practice:.2f}，已录任务里有多项不及格"})
    if attend is not None and attend < 60:
        out.append({"code": "attendance", "label": RULES["attendance"]["label"], "level": "fail",
                    "hint": f"出勤得分 {attend:.2f}，缺勤与迟到合计 {abnormal.get('abnormal', 0)} 次"})
    if done is not None and done < 0.15:
        rec = row.get("project_score")
        out.append({"code": "project", "label": RULES["project"]["label"], "level": "warn",
                    "hint": f"项目完成度 {done * 100:.0f}%" + (f"，项目得分仅 {rec:.1f}" if rec is not None else "")})
    if abnormal.get("abnormal", 0) >= 3:
        out.append({"code": "absence", "label": RULES["absence"]["label"], "level": "warn",
                    "hint": f"缺勤 {abnormal.get('absent', 0)} 次、迟到 {abnormal.get('late', 0)} 次"})
    return out


def queue(cls: str = "", include_sent: bool = False) -> dict:
    """待发清单：谁有预警、发不发得出、为什么跳过。"""
    contacts = store.contact_map()
    cfg = conf()
    rows = store.all_students()
    items, skipped = [], {"noEmail": 0, "recent": 0, "noAlert": 0}
    for r in rows:
        if cls and r["class_name"] != cls:
            continue
        abnormal = store.student_absent_count(r["student_no"])
        alerts = rules_of(r, abnormal)
        if not alerts:
            skipped["noAlert"] += 1
            continue
        mail = contacts.get(r["student_no"], "")
        if not mail:
            skipped["noEmail"] += 1
            continue
        fresh = [a for a in alerts if include_sent or not store.alert_recent(
            r["student_no"], a["code"], int(cfg["DEDUPE_DAYS"]))]
        if not fresh:
            skipped["recent"] += 1
            continue
        items.append({"sid": r["student_no"], "name": r["name"], "className": r["class_name"],
                      "email": mail, "total": r["total"], "alerts": fresh,
                      "allAlerts": alerts})
    return {"items": items, "skipped": skipped, "checked": len(rows), "ready": cfg["ready"],
            "smtpUser": cfg["SMTP_USER"], "hour": cfg["ALERT_HOUR"], "dedupeDays": int(cfg["DEDUPE_DAYS"])}


def subject_of(item: dict) -> str:
    return f"【成绩预警】{item['className']} · {item['name']}"


def body_of(item: dict) -> str:
    now = datetime.now()
    a = item["allAlerts"][0] if item.get("allAlerts") else item["alerts"][0]
    lines = [
        f"{item['name']}同学：",
        "",
        f"截至 {now.month}-{now.day:02d}，你的《路由交换技术》过程性考核情况如下：",
        "",
        f"综合总分：{item['total']:.2f}" if item.get("total") is not None else "综合总分：暂未出分",
    ]
    # 分项只写自己
    card = store.student_card(item["sid"]) or {}
    sm = card.get("summary", {})
    prac = card.get("practice", {})
    if sm:
        lines.append(f"出勤得分：{sm.get('attendance') if sm.get('attendance') is not None else '—'}"
                     f"　实操均分：{round(sm.get('practice'), 2) if sm.get('practice') is not None else '—'}"
                     f"　项目完成度：{(sm.get('projectDone') or 0) * 100:.0f}%"
                     f"（已录 {prac.get('recorded', 0)}/{prac.get('recorded', 0) + prac.get('missing', 0)} 项）")
    lines += ["", "触发预警："]
    for i, al in enumerate(item["allAlerts"], 1):
        lines.append(f"{i}. {al['label']} —— {al['hint']}")
    lines += ["", "建议："]
    for i, al in enumerate(item["allAlerts"], 1):
        lines.append(f"{i}. {ADVICE.get(al['code'], '')}")
    lines += ["",
              "本邮件由课程过程性考核系统自动发送，只包含你本人的数据，不含排名与同学信息。",
              "如需核对，请直接联系任课教师。",
              "",
              f"（发送时间 {now.strftime('%Y-%m-%d %H:%M')}）"]
    return "\n".join(lines)


def send(to: str, subject: str, body: str) -> tuple[bool, str]:
    cfg = conf()
    if not cfg["ready"]:
        return False, "未配置 SMTP_USER / SMTP_PASS（见 services/api/notify.env）"
    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = Header(subject, "utf-8")
    msg["From"] = formataddr((str(Header("课程过程性考核", "utf-8")), cfg["SMTP_FROM"] or cfg["SMTP_USER"]))
    msg["To"] = to
    msg["Date"] = formatdate(localtime=True)
    last = ""
    for attempt in range(3):          # 网络抖动重试，避免整批失败
        try:
            ctx = ssl.create_default_context()
            with smtplib.SMTP_SSL(cfg["SMTP_HOST"], int(cfg["SMTP_PORT"]), context=ctx, timeout=20) as s:
                s.login(cfg["SMTP_USER"], cfg["SMTP_PASS"])
                s.sendmail(cfg["SMTP_FROM"] or cfg["SMTP_USER"], [to], msg.as_string())
            return True, "ok"
        except Exception as e:
            last = f"{type(e).__name__}: {e}"[:200]
            if attempt < 2:
                time.sleep(1.5)
    return False, last


def run(dry: bool = False, limit: int = 0) -> dict:
    """跑一次预警：dry=True 只出清单不发信。"""
    q = queue()
    items = q["items"][:limit] if limit else q["items"]
    sent, failed = 0, 0
    results = []
    if dry:
        for it in items:
            results.append({"sid": it["sid"], "name": it["name"], "email": it["email"],
                            "subject": subject_of(it), "alerts": [a["code"] for a in it["alerts"]]})
        return {"dry": True, "queue": len(items), **{k: q[k] for k in ("skipped", "checked", "ready")},
                "results": results}
    for it in items:
        sub, bod = subject_of(it), body_of(it)
        ok, note = send(it["email"], sub, bod)
        for al in it["alerts"]:
            store.log_alert(it["sid"], al["code"], al["level"], sub, ok, note)
        sent += 1 if ok else 0
        failed += 0 if ok else 1
        results.append({"sid": it["sid"], "name": it["name"], "ok": ok, "err": note})
    store.log("alert", "send" if not dry else "dry", len(items), failed == 0,
              f"成功 {sent} 失败 {failed}")
    return {"dry": False, "queue": len(items), "sent": sent, "failed": failed,
            "results": results, "ready": q["ready"]}


def test_send(sid: str) -> dict:
    """给指定学号发一封测试邮件（不受 7 天去重限制，便于验证 SMTP）。"""
    contacts = store.contact_map()
    row = next((r for r in store.all_students() if r["student_no"] == sid), None)
    if not row:
        return {"ok": False, "error": "没有该学号"}
    mail = contacts.get(sid)
    if not mail:
        return {"ok": False, "error": "该学生还没有登记邮箱"}
    abnormal = store.student_absent_count(sid)
    alerts = rules_of(row, abnormal)
    item = {"sid": sid, "name": row["name"], "className": row["class_name"], "email": mail,
            "total": row["total"], "alerts": alerts, "allAlerts": alerts}
    ok, note = send(mail, subject_of(item), body_of(item))
    store.log_alert(sid, "test", "info", subject_of(item), ok, note)
    return {"ok": ok, "to": mail, "err": "" if ok else note}


def daily() -> dict:
    """定时入口：没配 SMTP 就跳过，不阻塞调度线程。"""
    if not conf()["ready"]:
        store.log("alert", "daily", 0, True, "未配置 SMTP，跳过")
        return {"skipped": "smtp-not-ready"}
    return run(dry=False)
