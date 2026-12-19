# -*- coding: utf-8 -*-
"""工作台 Agent 层：把页面能力收成工具，交给模型（豆包/OpenAI 兼容）调度。

设计原则：
1. 页面按钮与 AI 共用同一批接口，不另算一套口径；
2. 第一版只放只读工具，任何写操作都先返回预览、等人工确认（P2）；
3. 模型配置走环境变量，没配 Key 时明确返回「未启用」，不假装能用。
"""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request

API = os.getenv("WORKBENCH_SELF_API", "http://127.0.0.1:8000/api/v1")
LLM_KEY = os.getenv("WORKBENCH_LLM_KEY") or os.getenv("ARK_API_KEY") or ""
LLM_BASE = (os.getenv("WORKBENCH_LLM_BASE") or "https://ark.cn-beijing.volces.com/api/v3").rstrip("/")
LLM_MODEL = os.getenv("WORKBENCH_LLM_MODEL") or ""


def _get(path: str, params: dict | None = None, timeout: int = 60):
    qs = ("?" + urllib.parse.urlencode(params)) if params else ""
    req = urllib.request.Request(API + path + qs, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


# -------------------------------- 工具表 --------------------------------
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "today_lessons",
            "description": "读取今天的课表：班级、课程、节次、上课时间、地点。回答“今天几节课/什么时候上课”时先调它。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "attendance_sessions",
            "description": "列出最近考勤场次及应到/实到/异常人数与出勤率，用于概览与找场次 id。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "attendance_detail",
            "description": "读取某个考勤场次的逐个学生状态（出勤/迟到/请假/缺勤）与汇总。",
            "parameters": {
                "type": "object",
                "properties": {"session_id": {"type": "string", "description": "场次 id，取自 attendance_sessions"}},
                "required": ["session_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "score_summary",
            "description": "读取某班综合成绩（飞书学生表公式汇总）：总分、排名、课堂表现、出勤、实操均分、项目完成度。",
            "parameters": {
                "type": "object",
                "properties": {"cls": {"type": "string", "description": "班级名，如 计网25级01班；留空为全部班级"}},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "classroom_records",
            "description": "读取课堂表现加减分明细（日期、学号、姓名、加减分、原因）。",
            "parameters": {
                "type": "object",
                "properties": {"cls": {"type": "string", "description": "班级名，留空为全部"}},
                "required": [],
            },
        },
    },
]


def _trim(payload: dict, keys: list[str], limit: int = 12) -> dict:
    """只回给模型必要字段，避免把整张表塞进上下文。"""
    rows = payload.get("rows") or payload.get("records") or payload.get("items") or []
    out = [{k: r.get(k) for k in keys if k in r} for r in rows[:limit]]
    return {"count": len(rows), "rows": out}


def run_tool(name: str, args: dict) -> dict:
    if name == "today_lessons":
        p = _get("/lessons")
        return _trim({"rows": p.get("items") or []},
                     ["className", "course", "period", "start", "end", "room"])
    if name == "attendance_sessions":
        p = _get("/attendance/sessions")
        return _trim({"rows": p.get("items") or []},
                     ["id", "className", "date", "session", "expected", "present", "rate"])
    if name == "attendance_detail":
        sid = str(args.get("session_id") or "")
        if not sid:
            return {"error": "缺少 session_id"}
        p = _get(f"/attendance/{urllib.parse.quote(sid)}")
        rec = p.get("records") or []
        bad = [{"name": r.get("name"), "status": r.get("status")} for r in rec
               if r.get("status") not in ("present", None)]
        return {"session": p.get("session"), "summary": p.get("summary"),
                "abnormal": bad[:20], "students": len(rec)}
    if name == "score_summary":
        p = _get("/scores/summary", {"cls": args.get("cls", "")})
        return _trim(p, ["name", "className", "total", "rank", "classroom", "attendance",
                         "practice", "projectScore"])
    if name == "classroom_records":
        p = _get("/scores/classroom", {"cls": args.get("cls", "")})
        return _trim(p, ["date", "name", "delta", "reason", "className"])
    return {"error": f"未知工具：{name}"}


# ---------------------------- 指令队列（页面点发送 → 定时任务接单） ----------------------------
_QUEUE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "..", "..", "data", "agent_tasks.json")


def _queue_path() -> str:
    from app.config import DATA_DIR
    return os.path.join(DATA_DIR, "agent_tasks.json")


def _read_queue() -> list[dict]:
    p = _queue_path()
    if not os.path.exists(p):
        return []
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _write_queue(items: list[dict]) -> None:
    p = _queue_path()
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items[-120:], f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def add_task(text: str, page: str = "", cls: str = "", note: str = "") -> dict:
    import uuid
    from datetime import datetime
    items = _read_queue()
    task = {"id": uuid.uuid4().hex[:12], "text": text.strip()[:4000], "page": page,
            "cls": cls, "note": note, "status": "pending", "result": "", "ok": None,
            "createdAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "claimedAt": "", "finishedAt": ""}
    items.append(task)
    _write_queue(items)
    return task


def list_tasks(status: str = "", limit: int = 20) -> list[dict]:
    items = _read_queue()
    if status:
        items = [t for t in items if t.get("status") == status]
    return items[-limit:][::-1]


def claim_task(tid: str) -> dict | None:
    from datetime import datetime
    items = _read_queue()
    for t in items:
        if t.get("id") == tid:
            if t.get("status") != "pending":
                return None
            t["status"] = "running"
            t["claimedAt"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            _write_queue(items)
            return t
    return None


def finish_task(tid: str, result: str, ok: bool = True) -> bool:
    from datetime import datetime
    items = _read_queue()
    for t in items:
        if t.get("id") == tid:
            t["status"] = "done" if ok else "failed"
            t["result"] = (result or "")[:4000]
            t["ok"] = ok
            t["finishedAt"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            _write_queue(items)
            return True
    return False


# -------------------------------- 模型调用 --------------------------------
def status() -> dict:
    return {
        "enabled": bool(LLM_KEY and LLM_MODEL),
        "model": LLM_MODEL or "",
        "base": LLM_BASE,
        "tools": [t["function"]["name"] for t in TOOLS],
        "hint": "" if (LLM_KEY and LLM_MODEL) else "未配置模型：设置 WORKBENCH_LLM_KEY 与 WORKBENCH_LLM_MODEL 后重启后端",
    }


def _chat_once(messages: list[dict]) -> dict:
    body = json.dumps({"model": LLM_MODEL, "messages": messages, "tools": TOOLS,
                       "tool_choice": "auto", "temperature": 0.3},
                      ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        LLM_BASE + "/chat/completions", data=body,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {LLM_KEY}"})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read().decode("utf-8"))


SYSTEM = (
    "你是「教师工作台」的内置助手，面向某高职院校计算机网络技术专业教师。"
    "回答必须基于工具返回的真实数据，不要编造；查不到就说明查不到。"
    "中文、简短、先给结论；涉及成绩或考勤数字时点明班级与口径。"
    "当前版本只有只读工具：可以查询，但不能写入；用户要求改数据时要说明需在页面上确认写入。"
)


def chat(messages: list[dict]) -> dict:
    if not (LLM_KEY and LLM_MODEL):
        return {"ok": False, "error": status()["hint"], "messages": []}
    msgs = [{"role": "system", "content": SYSTEM}, *messages[-8:]]
    trace = []
    for _ in range(4):
        try:
            resp = _chat_once(msgs)
        except Exception as e:  # 网络或鉴权问题直接回给前端，不吞掉
            return {"ok": False, "error": f"模型调用失败：{e}", "messages": msgs[1:]}
        msg = (resp.get("choices") or [{}])[0].get("message") or {}
        calls = msg.get("tool_calls") or []
        msgs.append({"role": "assistant", "content": msg.get("content") or "",
                     **({"tool_calls": calls} if calls else {})})
        if not calls:
            return {"ok": True, "reply": msg.get("content") or "", "trace": trace,
                    "messages": msgs[1:]}
        for call in calls:
            fn = call.get("function") or {}
            name = fn.get("name") or ""
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            result = run_tool(name, args)
            trace.append({"tool": name, "args": args})
            msgs.append({"role": "tool", "tool_call_id": call.get("id"), "name": name,
                         "content": json.dumps(result, ensure_ascii=False)})
    return {"ok": False, "error": "工具调用超过 4 轮仍未收敛", "trace": trace,
            "messages": msgs[1:]}

