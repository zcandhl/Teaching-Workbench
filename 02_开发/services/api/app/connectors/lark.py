# -*- coding: utf-8 -*-
"""飞书多维表格连接器（读 + 写考勤）。

走本机已登录的 lark-cli（`--as user`），不自己存 token；读不到就返回 (None, 原因)，
由上层降级到本地库或演示数据，不重试登录。
考勤只写「考勤场次表」「考勤异常表」，出勤汇总表与出勤得分由查找引用自动刷新。
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from typing import Any

from app import courses as course_registry
from app import store
from app.config import DATA_DIR, FALLBACK_CLASSES, PERIODS

# 表 ID 不再写死：按当前课程（contextvar）从课程注册表取，
# 老调用点 `lark.T_STU` / `lark.BASE_TOKEN` 的写法保持不变，由模块级 __getattr__ 动态解析。
_T_KEYS = {
    "T_STU": "stu",              # 学生表
    "T_CLASSROOM": "classroom",  # 课堂表现成绩表（加减分明细）
    "T_PRACTICE": "practice",    # 实操成绩表
    "T_ATT_SUM": "att_sum",      # 出勤汇总表
    "T_ATT_SESS": "att_sess",    # 考勤场次表
    "T_ATT_BAD": "att_bad",      # 考勤异常表
    "T_GJ": "gongjia",           # 公假登记表
}


def __getattr__(name: str):
    if name == "BASE_TOKEN":
        return course_registry.base_token()
    key = _T_KEYS.get(name)
    if key:
        return course_registry.table(key)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _base() -> str:
    return course_registry.base_token()


def _t(key: str) -> str:
    return course_registry.table(key)

TTL = 180  # 表格数据缓存 3 分钟


_CLI_CACHE: str | None = None


def _cli_candidates() -> list[str]:
    """lark-cli 可能的位置：显式环境变量 → PATH → 已知安装目录（通配扫描）。"""
    out: list[str] = []
    for name in ("LARK_CLI", "LARK_CLI_PATH", "LARK_CLI_EXE"):
        v = (os.environ.get(name) or "").strip().strip('"')
        if v:
            out.append(v)
    hit = shutil.which("lark-cli")
    if hit:
        out.append(hit)
    # 豆包沙箱里 lark-cli 装在 override_dlcs 目录，普通命令行启动服务时 PATH 里没有它
    local = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~\\AppData\\Local")
    patterns = [
        os.path.join(local, "Doubao", "User Data", "Profile *", "sandbox_envs_dir",
                     "envs", "*", "override_dlcs", "lark-cli.exe"),
        os.path.join(os.path.expanduser("~"), "AppData", "Local", "Doubao", "User Data",
                     "Profile *", "sandbox_envs_dir", "envs", "*", "override_dlcs",
                     "lark-cli.exe"),
        # 新版客户端目录叫 DoubaoWork（不是 Doubao），同样按用户目录通配扫描
        os.path.join(local, "DoubaoWork", "User Data", "*", "sandbox_envs_dir",
                     "envs", "*", "override_dlcs", "lark-cli.exe"),
        os.path.join(os.path.expanduser("~"), "AppData", "Local", "DoubaoWork",
                     "User Data", "*", "sandbox_envs_dir", "envs", "*", "override_dlcs",
                     "lark-cli.exe"),
        os.path.join(os.path.expanduser("~"), ".local", "bin", "lark-cli.exe"),
        os.path.join(os.environ.get("APPDATA") or "", "npm", "lark-cli.cmd"),
    ]
    for pat in patterns:
        if not pat:
            continue
        try:
            import glob
            out.extend(sorted(glob.glob(pat), reverse=True))
        except Exception:
            pass
    return out


def available() -> tuple[bool, str]:
    global _CLI_CACHE
    if _CLI_CACHE and os.path.exists(_CLI_CACHE):
        return True, _CLI_CACHE
    for exe in _cli_candidates():
        if exe and os.path.exists(exe):
            _CLI_CACHE = exe
            return True, exe
    return False, "本机未找到 lark-cli"


_PROBE_CACHE: tuple[float, bool, str] = (0.0, False, "")


def probe(ttl: int = 300) -> tuple[bool, str]:
    """真实探测飞书能不能读：真打一次小表（只取 1 行），结果缓存 5 分钟。

    健康检查不能再只看 lark-cli.exe 在不在——那玩意儿永远在，登录态却天天过期。
    一次探测最多每 5 分钟打一次，不会给飞书造成压力。
    """
    global _PROBE_CACHE
    ts, ok, note = _PROBE_CACHE
    if ts and time.time() - ts < ttl:
        return ok, note
    rows, note = list_records(_t("stu"), limit=1)
    ok = rows is not None
    if not ok:
        age, _ = credential_age()
        if age >= 0 and "后台" not in note:
            note = f"{note}（后台令牌 {age} 分钟前注入）"
    _PROBE_CACHE = (time.time(), ok, note)
    return ok, note


_CLI_LOCK = threading.Lock()
_AUTH_HINTS = ("authorization", "tempory token", "temporary token", "invalid token",
               "not_configured", "not configured")

# lark-cli 的登录态是豆包沙箱按「每次工具调用」注入的短期令牌，换一次调用就换一次 token，
# 老 token 立刻判失效（parse temporary token）。所以：
# 1) 只有当前进程环境里没有 token 时才用 data/lark_env.json 兜底；
# 2) 后端常驻进程不能自己写飞书，写入交给定时任务（每次都是新的沙箱进程，令牌有效）。
_CRED_FILE = os.path.join(DATA_DIR, "lark_env.json")
_CRED_CACHE: tuple[float, dict] = (0.0, {})


def _cli_env() -> dict:
    """子进程环境：以当前进程环境为准；没有 token 才用凭据文件兜底（绝不覆盖新令牌）。"""
    global _CRED_CACHE
    env = os.environ.copy()
    if env.get("DOUBAO_OFFICE_CLI_TOKEN"):
        return env
    try:
        mtime = os.path.getmtime(_CRED_FILE)
        ts, cached = _CRED_CACHE
        if ts != mtime or not cached:
            with open(_CRED_FILE, "r", encoding="utf-8") as f:
                payload = json.load(f)
            cached = {k: str(v) for k, v in (payload.get("env") or {}).items() if v}
            _CRED_CACHE = (mtime, cached)
        env.update(cached)
    except Exception:
        pass
    return env


def credential_age() -> tuple[int, str]:
    """凭据文件里 token 写入距今多少分钟：返回 (分钟, 说明)，没有文件返回 (-1, 说明)。"""
    try:
        with open(_CRED_FILE, "r", encoding="utf-8") as f:
            payload = json.load(f)
        ts = float(payload.get("updated") or 0)
        if not ts:
            return -1, "凭据文件缺时间"
        return int((time.time() - ts) / 60), "ok"
    except Exception as e:
        return -1, f"没有凭据文件（{e}）"


# 鉴权失效后的静默窗口：避免一次失败后还被反复调用，白跑网络、白等 12 秒，也防止被飞书限频
_GATE_UNTIL = 0.0
_GATE_REASON = ""
_LAST_LIVE = 0.0          # 最近一次真的打到飞书的时间（进程内）
LIVE_MIN_INTERVAL = 20    # 两次实时回源至少隔 20 秒，防止连点刷新把 IP 打到限频


def live_recently(seconds: int = LIVE_MIN_INTERVAL) -> tuple[bool, str]:
    """20 秒内刚回源过就不再打飞书：界面连点刷新是最容易被限流打中的场景。"""
    el = time.time() - _LAST_LIVE
    if el < seconds:
        return True, f"刚刚已回源飞书（{int(el)} 秒内不重复请求）"
    return False, ""


def read_blocked() -> tuple[bool, str]:
    """实时读取是否被暂时挡住（鉴权失效静默期 / 后台没有可用令牌）。"""
    if time.time() < _GATE_UNTIL:
        return True, _GATE_REASON
    if not os.environ.get("DOUBAO_OFFICE_CLI_TOKEN"):
        age, _ = credential_age()
        if age < 0:
            return True, "后台没有飞书令牌（凭据文件不存在），实时读取不可用"
        if age > 10:
            return True, f"后台飞书令牌是 {age} 分钟前注入的短期令牌，早已过期"
    return False, ""


def _run(args: list[str], timeout: int = 60) -> tuple[str | None, str]:
    """串行调用 lark-cli：并发调用会争抢 token 刷新，出现"登录态失效"假报错。

    任何非超时失败都退避重试（最多 3 次）：实测有 "ext err：parse temporary…"
    这类服务端瞬时错误，重试一次就能过；鉴权类报错多半是别的进程刚刷完 token。
    """
    ok, exe_or_msg = available()
    if not ok:
        return None, exe_or_msg
    blocked, why = read_blocked()
    if blocked:
        return None, why
    cmd = [exe_or_msg, "base", *args, "--as", "user"]
    last_err = ""
    global _LAST_LIVE
    for attempt in range(3):
        try:
            with _CLI_LOCK:
                _LAST_LIVE = time.time()
                r = subprocess.run(cmd, capture_output=True, text=True, env=_cli_env(),
                                   encoding="utf-8", timeout=timeout)
        except Exception as e:  # 超时或进程起不来都不重试
            return None, f"调用失败：{e}"
        if r.returncode == 0:
            return r.stdout, "ok"
        last_err = (r.stderr or r.stdout or f"exit {r.returncode}")[:300].replace("\n", " ")
        logging.getLogger("lark").warning("lark-cli %s 失败 rc=%s: %s",
                                          args[:1], r.returncode, last_err)
        if any(h in last_err.lower() for h in ("429", "rate limit", "too many request", "限流")):
            break  # 限频就别再补刀了，重试只会更糟
        if attempt < 2:
            time.sleep(1.5 if any(h in last_err.lower() for h in _AUTH_HINTS) else 1.2)
            continue
        break
    low = last_err.lower()
    if any(h in low for h in _AUTH_HINTS):
        _GATE_UNTIL = time.time() + 300
        _GATE_REASON = f"飞书登录态失效，已暂停实时读取 5 分钟（{last_err[:80]}）"
        logging.getLogger("lark").warning("进入鉴权静默期 5 分钟：%s", last_err[:120])
    elif any(h in low for h in ("429", "rate limit", "frequency", "too many request", "限流")):
        # 真的被限频了就退得更远：10 分钟内不再打飞书，优先用本地库
        _GATE_UNTIL = time.time() + 600
        _GATE_REASON = "飞书接口触发限频（429），已暂停实时读取 10 分钟"
        logging.getLogger("lark").warning("飞书限频，静默 10 分钟：%s", last_err[:120])
    return None, last_err


def list_records(table_id: str, limit: int = 200) -> tuple[dict | None, str]:
    """返回 {"fields":[...], "rows":[[...],...], "ids":[...], "hasMore":bool}

    单页上限 200，超过就按 offset 逐页取完（考勤异常表会随学期累加）。
    """
    fields: list[str] = []
    rows: list[list] = []
    ids: list[str] = []
    offset = 0
    while True:
        out, note = _run(["+record-list", "--base-token", _base(), "--table-id", table_id,
                          "--format", "json", "--limit", str(min(limit, 200)),
                          "--offset", str(offset)])
        if out is None:
            return None, note
        try:
            payload = json.loads(out)
        except Exception:
            return None, "lark-cli 返回不是 JSON"
        if not payload.get("ok", True):
            return None, str(payload.get("error") or payload.get("msg") or "接口返回 ok=false")[:200]
        data = payload.get("data") or {}
        if not fields:
            fields = data.get("fields") or []
        page = data.get("data") or []
        rows += page
        ids += data.get("record_id_list") or []
        offset += len(page)
        if not data.get("has_more") or not page:
            break
    return {"fields": fields, "rows": rows, "ids": ids,
            "hasMore": False}, "ok"


def _friendly(note: str) -> str:
    """把 lark-cli 的原始报错换成一句人话，不让 JSON 串跑到页面上。"""
    n = (note or "").strip()
    low = n.lower()
    if not n:
        return "飞书读取失败"
    if "authorization" in low or "tempory token" in low or "temporary token" in low:
        return "飞书登录态失效，显示缓存"
    if "not_configured" in low or "not configured" in low:
        return "飞书凭据未刷新（后台运行环境没有 lark-cli 登录态）"
    if "invalid json" in low or "parse error" in low:
        return "飞书返回格式异常，显示缓存"
    if "not found" in low or "未找到" in n:
        return "本机没找到 lark-cli"
    if len(n) > 60:
        n = n[:60].rstrip() + "…"
    return n.replace("{", "（").replace("}", "）").replace('"', "")


def cached_records(table_id: str, force: bool = False) -> tuple[dict | None, str, str]:
    """带快照缓存；返回 (数据, 说明, 来源 live|snapshot|none)。"""
    key = f"lark:{table_id}"
    if not force:
        hit, _ = store.get(key, TTL)
        if hit:
            return hit, "缓存 3 分钟", "snapshot"
    rec, note = list_records(table_id)
    if rec:
        store.put(key, rec)
        return rec, note, "live"
    hit, _ = store.get(key)
    if hit:
        return hit, f"实时读取失败（{_friendly(note)}）", "snapshot"
    return None, _friendly(note), "none"


def row_to_dict(rec: dict) -> list[dict]:
    """把列数组行转成 {字段名: 值} 列表。"""
    fields = rec.get("fields") or []
    return [{fields[i]: row[i] for i in range(min(len(fields), len(row)))}
            for row in (rec.get("rows") or [])]


def _text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, list):
        return "".join(_text(x) for x in v)
    if isinstance(v, dict):
        return str(v.get("text") or v.get("name") or v.get("id") or "")
    return str(v).strip()


def _num(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except Exception:
        return None


# ============================ 考勤（飞书为唯一数据源） ============================
# 场次表：场次(日期+班级) / 班级 / 应到 / 实到 / 异常 / 出勤率 / 日期
# 异常表：学号 / 姓名 / 班级 / 考勤日期 / 考勤状态 / 备注

COURSE_BY_CLASS = {c["className"]: c["course"] for c in FALLBACK_CLASSES}


def _course_for(cls: str) -> str:
    """课程名以当前学期课表为准（每学期课程不同），取不到再用兜底配置。"""
    try:
        from app.current_classes import course_for      # 延迟导入，避免循环
        name = course_for(cls)
        if name:
            return name
    except Exception:
        pass
    return COURSE_BY_CLASS.get(cls, "路由交换技术")

# 异常表「考勤状态」选项 → 页面状态
STATE_MAP = {"缺勤": "absent", "未签到": "absent", "病假": "leave", "事假": "leave",
             "公假": "leave", "迟到": "late", "早退": "late", "代签": "signed"}
LEAVE_CODE = {"病假": 7, "事假": 8, "公假": 12}


def _d10(v: Any) -> str:
    """日期字段可能带时间与时区，统一取 YYYY-MM-DD。"""
    s = _text(v)
    return s[:10] if len(s) >= 10 else s


def _rows_with_id(table_id: str, force: bool = False) -> tuple[list[dict] | None, str, str]:
    rec, note, src = cached_records(table_id, force)
    if not rec:
        return None, note, src
    rows = row_to_dict(rec)
    ids = rec.get("ids") or []
    for i, r in enumerate(rows):
        if i < len(ids):
            r["_id"] = ids[i]
    return rows, note, src


def roster(force: bool = False) -> dict[str, dict]:
    """学号 → {name, cls}，来自飞书「学生表」。"""
    rows, _note, _src = _rows_with_id(_t("stu"), force)
    out: dict[str, dict] = {}
    for r in rows or []:
        sid = _text(r.get("学号"))
        if not sid:
            continue
        out[sid] = {"name": _text(r.get("学生姓名")), "cls": _text(r.get("班级"))}
    return out


def _lessons_by_class(date_full: str) -> dict[str, dict]:
    """本地课表（SQLite），只用来补节次、开始时间、课程名，不打学习通。"""
    try:
        items, _ = store.lessons(date_full)
    except Exception:
        return {}
    return {it.get("className") or "": it for it in items}


def _local_meta(need: set[tuple[str, str]]) -> dict[tuple[str, str], dict]:
    """本地库里的历史场次（上次采集留下的节次/时间/课程），用于补齐飞书表没有的列。"""
    try:
        items, _ = store.sessions(500)
    except Exception:
        return {}
    year = datetime.now().strftime("%Y")
    out: dict[tuple[str, str], dict] = {}
    for it in items:
        d = it.get("dateFull") or it.get("date") or ""
        dfull = d if len(d) >= 10 else f"{year}-{d}"
        key = (dfull, it.get("className") or "")
        if key in need and key not in out:
            out[key] = it
    return out


def _label(dfull: str, start: str, cls: str, session: str = "") -> str:
    short = dfull[5:] if len(dfull) >= 10 else dfull
    mid = f"{start} " if start else ""
    tail = f" {session}" if session else ""
    return f"{short} · {mid}{cls}{tail}"


def split_key(value: str) -> tuple[str, str, str]:
    """拆「场次」文本：2026-11-27 计网25级60班 1-2节 → (日期, 班级, 节次)。

    老记录没有节次，第三段为空；班名不含空格，按空格切就够用。
    """
    parts = (value or "").split()
    date = parts[0] if parts else ""
    cls = parts[1] if len(parts) > 1 else ""
    session = " ".join(parts[2:]) if len(parts) > 2 else ""
    return date, cls, session


def mark_attendance(cls: str, date_full: str, session: str, sid: str, name: str,
                    status_text: str, note: str = "工作台手改") -> tuple[bool, str]:
    """手工改判单个学生状态（备份手段）。

    status_text: 缺勤 / 未签到 / 病假 / 事假 / 公假 / 迟到 / 早退 / 代签；
    传 "已到课" 表示清掉异常记录（恢复为正常出勤）。
    同班同日同节次按学号定位，找到就更新，找不到就新建。
    """
    rows, bnote, _ = _rows_with_id(_t("att_bad"), force=True)
    if rows is None:
        return False, f"异常表读取失败：{bnote}"
    target = None
    for r in rows:
        if (_text(r.get("班级")) != cls or _d10(r.get("考勤日期")) != date_full
                or _text(r.get("学号")) != sid):
            continue
        rp = _text(r.get("节次"))
        if session and rp and rp != session:
            continue
        target = r
        break

    if status_text in ("已到课", "正常", ""):
        if not target:
            return True, "本来就没有异常记录"
        out, n = _run(["+record-delete", "--base-token", _base(),
                       "--table-id", _t("att_bad"), "--record-id", target["_id"], "--yes"])
        if out is None:
            return False, f"删除异常记录失败：{n}"
        store.drop(f"lark:{_t("att_bad")}")
        return True, "已恢复为正常出勤（删除异常记录）"

    if status_text not in set(STATE_MAP.keys()):
        return False, f"不支持的状态：{status_text}"
    patch = {"考勤状态": [status_text], "备注": note, "姓名": name or _text(target.get("姓名") if target else "")}
    if target:
        ok, n = _batch(_t("att_bad"), ["+record-batch-update", "--json",
                                  json.dumps({"update_records": {target["_id"]: patch}}, ensure_ascii=False)])
        if not ok:
            return False, f"异常表更新失败：{n}"
        msg = "异常记录已更新"
    else:
        rec = {"班级": cls, "考勤日期": date_full, "节次": session,
               "学号": sid, "姓名": name or "", "考勤状态": [status_text], "备注": note}
        ok, n = _batch(_t("att_bad"), ["+record-batch-create", "--json",
                                  json.dumps({"create_records": [rec]}, ensure_ascii=False)])
        if not ok:
            return False, f"异常表新建失败：{n}"
        msg = "新建异常记录"
    store.drop(f"lark:{_t("att_bad")}")
    return True, msg


def _hm(value: str) -> int | None:
    """把「14:30」换成当日分钟数。"""
    m = re.match(r"(\d{1,2}):(\d{2})", (value or "").strip())
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def _period_count(label: str) -> int:
    """「5-6节」→ 2 节；只有一节时按 1 节算。"""
    nums = [int(x) for x in re.findall(r"\d+", label or "")]
    if len(nums) >= 2 and nums[1] > nums[0]:
        return nums[1] - nums[0] + 1
    return 1


def _session_state(dfull: str, start: str, session: str, end: str = "") -> str:
    """按日期+作息判断场次状态：pending 未开始 / running 进行中 / done 已结束。

    只拿「是不是今天」判断会把上午的课一直挂在进行中，必须以结束时间为界。
    """
    today = datetime.now().strftime("%Y-%m-%d")
    if dfull and dfull > today:
        return "pending"
    if dfull and dfull < today:
        return "done"
    smin = _hm(start)
    if smin is None:
        return "done"
    emin = _hm(end)
    if emin is None:
        n = max(1, _period_count(session))
        emin = smin + 45 * n + 10 * (n - 1)   # 与课表一致：14:30 的 5-6 节 16:10 下课
    now = datetime.now().hour * 60 + datetime.now().minute
    if now < smin:
        return "pending"
    return "running" if now < emin else "done"


def attendance_sessions(force: bool = False) -> tuple[list[dict] | None, str, str]:
    """场次列表：整表读自「考勤场次表」，节次/时间用本地课表补充。"""
    rows, note, src = _rows_with_id(_t("att_sess"), force)
    if rows is None:
        return None, note, src
    today = datetime.now().strftime("%Y-%m-%d")
    need = {(_d10(r.get("日期")), _text(r.get("班级"))) for r in rows}
    local = _local_meta(need)
    lessons_cache: dict[str, dict[str, dict]] = {}
    items: list[dict] = []
    for r in rows:
        dfull = _d10(r.get("日期"))
        cls = _text(r.get("班级"))
        if not dfull or not cls:
            continue
        if dfull not in lessons_cache:
            lessons_cache[dfull] = _lessons_by_class(dfull)
        ls = lessons_cache[dfull].get(cls) or local.get((dfull, cls)) or {}
        need_n = int(_num(r.get("应到人数")) or 0)
        got = int(_num(r.get("实到人数")) or 0)
        exc = int(_num(r.get("异常人数")) or 0)
        start = ls.get("start") or ls.get("time") or ""
        # 节次优先读独立字段，老记录没有该列才回退到「场次」文本第三段
        field_session = _text(r.get("节次"))
        parsed = split_key(_text(r.get("场次")))[2]
        session = field_session or parsed or ls.get("period") or ls.get("session") or ""
        if not start and session:   # 没课表就按作息表推开始时间
            m = re.match(r"\d+", session)
            if m and int(m.group()) in PERIODS:
                start = PERIODS[int(m.group())][0]
        items.append({
            "id": r.get("_id") or "",
            "label": _label(dfull, start, cls, session),
            "sub": f"应到 {need_n} · 实到 {got} · 异常 {exc}",
            "state": _session_state(dfull, start, session, ls.get("end") or ""),
            "className": cls,
            "classId": ls.get("classId") or "",
            "session": session,
            "beginNumber": int(ls.get("beginNumber") or 0),
            "course": ls.get("course") or _course_for(cls),
            "date": dfull[5:],
            "time": start,
            "dateFull": dfull,
            "expected": need_n,
            "present": got,
            "abnormal": exc,
            "rate": _num(r.get("出勤率")),
        })
    items.sort(key=lambda x: (x["dateFull"], x["time"]), reverse=True)
    return items, note, src


def _merge_records(cls: str, date_full: str, bad_rows: list[dict],
                   people: dict[str, dict], session: str = "") -> list[dict]:
    """花名册 + 异常表 → 页面明细：异常表里有的按状态标，其余视为已到课。

    同日同班可能有两个大节，异常表有「节次」时按节次过滤，避免串场。
    """
    bad: dict[str, dict] = {}
    for r in bad_rows:
        if _text(r.get("班级")) != cls or _d10(r.get("考勤日期")) != date_full:
            continue
        rp = _text(r.get("节次"))
        if session and rp and rp != session:
            continue
        sid = _text(r.get("学号"))
        if sid:
            bad[sid] = r

    def _one(sid: str, name: str, b: dict | None) -> dict:
        if not b:
            return {"id": sid, "name": name, "status": "signed", "leaveCode": None,
                    "signedAt": None, "source": "lark", "note": "飞书：已到课"}
        st = (_text(b.get("考勤状态")) or "").strip()
        status = STATE_MAP.get(st, "absent")
        return {"id": sid, "name": name or _text(b.get("姓名")), "status": status,
                "leaveCode": LEAVE_CODE.get(st), "signedAt": None, "source": "lark",
                "note": f"飞书：{st}" if st else "飞书同步"}

    records: list[dict] = []
    seen: set[str] = set()
    for sid, stu in people.items():
        if stu.get("cls") and stu["cls"] != cls:
            continue
        seen.add(sid)
        records.append(_one(sid, stu.get("name") or "", bad.get(sid)))
    for sid, b in bad.items():  # 异常表里有、花名册里没有（转班/退学等）
        if sid in seen:
            continue
        records.append(_one(sid, _text(b.get("姓名")), b))
        records[-1]["note"] += " · 不在花名册"
    return records


def attendance_detail(session_id: str, force: bool = False) -> tuple[dict | None, str, str]:
    """场次明细：场次表定位 + 异常表取异常 + 学生表取花名册。

    三张表各要一次 CLI 调用，串行太慢，异常表与花名册并行预取。
    """
    from concurrent.futures import ThreadPoolExecutor

    from app.domain import build_report_phrase, summarize

    pool = ThreadPoolExecutor(max_workers=2)
    f_bad = pool.submit(_rows_with_id, _t("att_bad"), force)
    f_stu = pool.submit(roster, force)
    try:
        rows, note, src = _rows_with_id(_t("att_sess"), force)
        if rows is None:            # token 刷新竞争导致的瞬时失败，退避重试一次
            time.sleep(1.0)
            rows, note, src = _rows_with_id(_t("att_sess"), force)
        if rows is None:
            return None, note, src
        target = next((r for r in rows if r.get("_id") == session_id), None)
        if not target:
            return None, "飞书场次表里没有这场签到", src

        dfull = _d10(target.get("日期"))
        cls = _text(target.get("班级"))
        parsed = split_key(_text(target.get("场次")))
        local = _local_meta({(dfull, cls)}).get((dfull, cls)) or {}
        ls = _lessons_by_class(dfull).get(cls) or local
        bad_rows, bnote, _ = f_bad.result()
        people = f_stu.result()
    finally:
        pool.shutdown(wait=False)
    if bad_rows is None:
        time.sleep(1.0)
        bad_rows, bnote, _ = _rows_with_id(_t("att_bad"), force)
    if bad_rows is None:
        return None, f"考勤异常表读取失败：{bnote}", src
    session = (_text(target.get("节次")) or parsed[2] or ls.get("period")
               or ls.get("session") or "")
    records = _merge_records(cls, dfull, bad_rows, people, session=session)
    summary = summarize(records)
    course = ls.get("course") or _course_for(cls)
    phrase = build_report_phrase(records, cls, session or "本节课", course)
    payload = {
        "session": {"id": session_id,
                    "label": _label(dfull, ls.get("start") or ls.get("time") or "", cls, session),
                    "className": cls, "session": session, "course": course,
                    "state": _session_state(dfull, ls.get("start") or ls.get("time") or "", session, ls.get("end") or "")},
        "records": records,
        "summary": summary,
        "phrase": phrase,
        "source": "lark",
        "fetchedAt": datetime.now().strftime("%m-%d %H:%M:%S"),
        "note": f"飞书 · 应到 {_text(target.get('应到人数'))} / 实到 {_text(target.get('实到人数'))}"
                f" / 异常 {_text(target.get('异常人数'))}",
    }
    return payload, "ok", src


@contextmanager
def _push_lock(wait: float = 45.0):
    """跨进程写锁：后端调度器与定时任务可能同一分钟都跑采集，靠它串行化。"""
    path = os.path.join(DATA_DIR, "push_attendance.lock")
    start = time.time()
    fd = None
    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR)
            break
        except FileExistsError:
            try:  # 上次进程异常退出留下的陈锁，超过 2 分钟直接清掉
                if time.time() - os.path.getmtime(path) > 120:
                    os.remove(path)
                    continue
            except OSError:
                pass
            if time.time() - start > wait:
                raise TimeoutError("等待飞书写锁超时")
            time.sleep(0.5)
    try:
        yield
    finally:
        if fd is not None:
            os.close(fd)
        try:
            os.remove(path)
        except OSError:
            pass


def _diff_row(old: dict, new: dict) -> bool:
    for k, v in new.items():
        if k in ("场次", "日期"):   # 场次是主键、日期格式由平台回写，不参与比较
            continue
        o = old.get(k)
        try:
            if float(o) != float(v):
                return True
        except (TypeError, ValueError):
            if _text(o) != _text(v):
                return True
    return False


def _batch(table_id: str, args: list[str]) -> tuple[bool, str]:
    out, note = _run([*args, "--base-token", _base(), "--table-id", table_id], timeout=120)
    return bool(out), note


# 实操成绩表里的非任务列（学号、公式汇总等），其余列一律视作任务列
META_FIELDS = {"学号", "姓名", "行政班", "已得分", "总成绩", "已录项数", "未录项数",
               "核心项目均分", "均分数值", "关联学生"}

_TASK_FIELDS_CACHE: tuple[float, set[str]] = (0.0, set())


def practice_task_fields(force: bool = False) -> tuple[set[str], str]:
    """实时取实操成绩表的任务列名。

    飞书表会增删/重命名任务列（如插入「任务二十三 交换及路由技术综合实战」后
    后续任务整体顺延），不能再用硬编码清单校验，否则登记会报「没有这个项目」。
    """
    global _TASK_FIELDS_CACHE
    ts, cached = _TASK_FIELDS_CACHE
    if not force and cached and time.time() - ts < TTL:
        return cached, "ok"
    rec, note = list_records(_t("practice"))
    if rec:
        fields = {str(f) for f in (rec.get("fields") or [])} - META_FIELDS
        if fields:
            _TASK_FIELDS_CACHE = (time.time(), fields)
            return fields, "ok"
    if cached:
        return cached, f"实时读取失败（{note}），使用缓存列名"
    return set(), note


def find_student(keyword: str, cls: str = "") -> tuple[dict | None, str]:
    """按学号或姓名在学生表里定位：返回 (学生行, 说明)，行内带 _id。"""
    rows, note, _ = _rows_with_id(_t("stu"), force=True)
    if rows is None:
        return None, f"学生表读取失败：{note}"
    kw = (keyword or "").strip()
    if not kw:
        return None, "请填写学号或姓名"
    hits = [r for r in rows
            if _text(r.get("学号")) == kw or _text(r.get("学生姓名")) == kw]
    if cls:
        same = [r for r in hits if _text(r.get("班级")) == cls]
        hits = same or hits
    if not hits:
        return None, f"学生表里没找到「{kw}」"
    if len(hits) > 1:
        names = "、".join(f"{_text(r.get('学生姓名'))}({_text(r.get('学号'))})" for r in hits[:5])
        return None, f"「{kw}」匹配到 {len(hits)} 人，请改用学号：{names}"
    return hits[0], "ok"


def quick_register_batch(items: list[dict], task: str = "", reason: str = "",
                         cls: str = "", dry: bool = False) -> dict:
    """批量登记：学生表/成绩表各只读一次，写入合并成 1 次更新 + 1 次新建。

    items: [{"who": "202510818", "score": 100}]，who 可为学号或姓名。
    """
    rows, note, _ = _rows_with_id(_t("stu"), force=True)
    if rows is None:
        return {"ok": False, "error": f"学生表读取失败：{note}"}

    def resolve(kw: str) -> tuple[dict | None, str]:
        kw = (kw or "").strip()
        if not kw:
            return None, "学号/姓名为空"
        hits = [r for r in rows if _text(r.get("学号")) == kw or _text(r.get("学生姓名")) == kw]
        same = [r for r in hits if _text(r.get("班级")) == cls]
        hits = same or hits
        if not hits:
            return None, f"学生表里没找到「{kw}」"
        if len(hits) > 1:
            names = "、".join(f"{_text(r.get('学生姓名'))}({_text(r.get('学号'))})" for r in hits[:5])
            return None, f"「{kw}」匹配到 {len(hits)} 人，请改用学号：{names}"
        return hits[0], "ok"

    results = []
    if task:
        fields, fnote = practice_task_fields()
        if not fields:
            return {"ok": False, "error": f"实操成绩表读取失败，无法确认项目列：{fnote}"}
        if task not in fields:
            return {"ok": False, "error": f"实操成绩表里没有这个项目：{task}"}
        prep, pnote, _ = _rows_with_id(_t("practice"), force=True)
        if prep is None:
            return {"ok": False, "error": f"实操成绩表读取失败：{pnote}"}
        exist = {_text(r.get("学号")): r["_id"] for r in prep}
        updates: dict[str, dict] = {}
        creates: list[dict] = []
        ok_idx: list[int] = []
        for it in items:
            stu, why = resolve(str(it.get("who") or ""))
            if stu is None:
                results.append({"who": str(it.get("who") or ""), "ok": False, "error": why})
                continue
            sid = _text(stu.get("学号"))
            sc = it.get("score")
            if sid in exist:
                updates[exist[sid]] = {task: sc}
                detail = "更新已有记录"
            else:
                creates.append({"学号": sid, "关联学生": [{"id": stu["_id"]}], task: sc})
                detail = "新建记录"
            results.append({"who": str(it.get("who") or ""), "ok": True,
                            "data": {"target": "practice", "student": _text(stu.get("学生姓名")),
                                     "sid": sid, "task": task, "score": sc, "detail": detail}})
            ok_idx.append(len(results) - 1)
        if dry:
            for i in ok_idx:
                results[i]["data"]["detail"] = "预演（未写入）"
            return {"ok": True, "done": len(ok_idx),
                    "failed": len(results) - len(ok_idx), "results": results, "dry": True}
        if updates:
            ok, msg = _batch(_t("practice"), ["+record-batch-update", "--json",
                                          json.dumps({"update_records": updates}, ensure_ascii=False)])
            if not ok:
                for i in ok_idx:
                    if results[i]["data"]["detail"] == "更新已有记录":
                        results[i]["ok"] = False
                        results[i]["error"] = f"写入失败：{msg}"
        if creates:
            ok, msg = _batch(_t("practice"), ["+record-batch-create", "--json",
                                          json.dumps({"create_records": creates}, ensure_ascii=False)])
            if not ok:
                for i in ok_idx:
                    if results[i]["data"]["detail"] == "新建记录":
                        results[i]["ok"] = False
                        results[i]["error"] = f"新建记录失败：{msg}"
        store.drop(f"lark:{_t("practice")}", f"lark:{_t("stu")}")
        done = sum(1 for r in results if r["ok"])
        return {"ok": done > 0, "done": done, "failed": len(results) - done, "results": results}

    # 课堂表现：批量新建，一次写入
    if not reason:
        return {"ok": False, "error": "登记课堂表现需要选择加减分原因"}
    recs, ok_idx = [], []
    for it in items:
        stu, why = resolve(str(it.get("who") or ""))
        if stu is None:
            results.append({"who": str(it.get("who") or ""), "ok": False, "error": why})
            continue
        recs.append({"关联学生": [{"id": stu["_id"]}],
                     "考核日期": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                     "加减分项": it.get("score"), "加减分原因": [reason]})
        results.append({"who": str(it.get("who") or ""), "ok": True,
                        "data": {"target": "classroom", "student": _text(stu.get("学生姓名")),
                                 "sid": _text(stu.get("学号")), "delta": it.get("score"),
                                 "reason": reason, "detail": "新建记录"}})
        ok_idx.append(len(results) - 1)
    if dry:
        for i in ok_idx:
            results[i]["data"]["detail"] = "预演（未写入）"
        return {"ok": True, "done": len(ok_idx),
                "failed": len(results) - len(ok_idx), "results": results, "dry": True}
    ok, msg = _batch(_t("classroom"), ["+record-batch-create", "--json",
                                  json.dumps({"create_records": recs}, ensure_ascii=False)])
    if not ok:
        for i in ok_idx:
            results[i]["ok"] = False
            results[i]["error"] = f"写入课堂表现失败：{msg}"
    else:
        store.drop(f"lark:{_t("classroom")}")
    done = sum(1 for r in results if r["ok"])
    return {"ok": done > 0, "done": done, "failed": len(results) - done, "results": results}


def quick_register(sid_or_name: str, task: str = "", score: float | None = None,
                   reason: str = "", cls: str = "", dry: bool = False) -> tuple[dict | None, str]:
    """快速登记：任务列 → 实操成绩表；只有加减分 → 课堂表现成绩表。"""
    stu, note = find_student(sid_or_name, cls)
    if stu is None:
        return None, note
    sid = _text(stu.get("学号"))
    name = _text(stu.get("学生姓名"))
    stu_ref = [{"id": stu["_id"]}]

    if task:
        fields, fnote = practice_task_fields()
        if not fields:
            return None, f"实操成绩表读取失败，无法确认项目列：{fnote}"
        if task not in fields:
            return None, f"实操成绩表里没有这个项目：{task}"
        if score is None:
            return None, "请填写分数"
        prep, pnote, _ = _rows_with_id(_t("practice"), force=True)
        if prep is None:
            return None, f"实操成绩表读取失败：{pnote}"
        hit = next((r for r in prep if _text(r.get("学号")) == sid), None)
        write = {"学号": sid, "关联学生": stu_ref, task: score} if not hit else {task: score}
        if dry:
            return {"target": "practice", "student": name, "sid": sid, "task": task,
                    "score": score, "detail": "预演（未写入）", "payload": write}, "ok"
        if hit:
            ok, msg = _batch(_t("practice"), ["+record-batch-update", "--json",
                                          json.dumps({"update_records": {hit["_id"]: {task: score}}},
                                                     ensure_ascii=False)])
            if not ok:
                return None, f"写入失败：{msg}"
            detail = "更新已有记录"
        else:
            ok, msg = _batch(_t("practice"), ["+record-batch-create", "--json",
                                          json.dumps({"create_records": [
                                              {"学号": sid, "关联学生": stu_ref, task: score}]},
                                              ensure_ascii=False)])
            if not ok:
                return None, f"新建记录失败：{msg}"
            detail = "新建记录"
        store.drop(f"lark:{_t("practice")}", f"lark:{_t("stu")}")
        return {"target": "practice", "student": name, "sid": sid,
                "task": task, "score": score, "detail": detail}, "ok"

    # 没有任务名：按课堂表现加减分登记
    if score is None:
        return None, "请填写加减分"
    if not reason:
        return None, "登记课堂表现需要选择加减分原因"
    payload = {"关联学生": stu_ref,
               "考核日期": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
               "加减分项": score, "加减分原因": [reason]}
    if dry:
        return {"target": "classroom", "student": name, "sid": sid, "delta": score,
                "reason": reason, "detail": "预演（未写入）", "payload": payload}, "ok"
    ok, msg = _batch(_t("classroom"), ["+record-batch-create", "--json",
                                  json.dumps({"create_records": [payload]}, ensure_ascii=False)])
    if not ok:
        return None, f"写入课堂表现失败：{msg}"
    store.drop(f"lark:{_t("classroom")}")
    return {"target": "classroom", "student": name, "sid": sid,
            "delta": score, "reason": reason, "detail": "新建记录"}, "ok"


def _bad_label(r: dict) -> str | None:
    """异常表「考勤状态」文案：0→未签到、5→缺勤、7病假、8事假、9/10迟到。

    公假按正常到课计，返回 None 表示不写异常表。
    """
    st = r.get("status")
    if st == "leave":
        code = r.get("leaveCode")
        if code == 12:
            return None
        return "病假" if code == 7 else "事假" if code == 8 else "公假"
    if st == "absent":
        return "缺勤" if r.get("signCode") == 5 else "未签到"
    if st == "late":
        return "迟到"
    return None


def push_attendance(date_full: str, cls: str, records: list[dict],
                    expected: int, present: int, abnormal: int,
                    session: str = "", course: str = "") -> tuple[bool, str]:
    """写飞书的对外入口：加跨进程文件锁，避免后端与定时任务同时写出一对重复场次。"""
    with _push_lock():
        return _push_attendance(date_full, cls, records, expected, present, abnormal, session,
                                course)


def _push_attendance(date_full: str, cls: str, records: list[dict],
                     expected: int, present: int, abnormal: int,
                     session: str = "", course: str = "") -> tuple[bool, str]:
    """采集完立刻把这一场写进飞书（场次表 upsert + 异常表增删改）。

    key 带上节次：同一天同一班可能有两个大节（1-2 节、5-6 节），只按日期+班级会串场。
    """
    sess, note, _ = _rows_with_id(_t("att_sess"), force=True)
    if sess is None:
        return False, f"场次表读取失败：{note}"
    key = f"{date_full} {cls}" + (f" {session}" if session else "")
    vals = {"场次": key, "班级": cls, "日期": date_full, "应到人数": expected,
            "实到人数": present, "异常人数": abnormal,
            "出勤率": round(present * 100 / expected, 2) if expected else 0}
    if course:
        vals["课程"] = course        # 每学期课程不同，写进独立字段，同班不同课不会混在一起
    if session:
        vals["节次"] = session   # 双写：文本主键里带节次，同时写进独立的「节次」字段方便筛选
    hits = [r for r in sess if _text(r.get("场次")) == key]
    old = hits[0] if hits else None
    msgs: list[str] = []
    if old:
        if _diff_row(old, vals):
            patch = {k: v for k, v in vals.items() if k not in ("场次", "日期")}
            ok1, n1 = _batch(_t("att_sess"), ["+record-batch-update", "--json",
                                         json.dumps({"update_records": {old["_id"]: patch}},
                                                    ensure_ascii=False)])
            if not ok1:
                return False, f"场次表更新失败：{n1}"
            msgs.append("场次更新")
    else:
        ok1, n1 = _batch(_t("att_sess"), ["+record-batch-create", "--json",
                                     json.dumps({"create_records": [vals]}, ensure_ascii=False)])
        if not ok1:
            return False, f"场次表新建失败：{n1}"
        msgs.append("场次新建")

    bad_rows, bnote, _ = _rows_with_id(_t("att_bad"), force=True)
    if bad_rows is None:
        return False, f"异常表读取失败：{bnote}"
    existing = {}
    for r in bad_rows:
        if _text(r.get("班级")) != cls or _d10(r.get("考勤日期")) != date_full:
            continue
        if session and _text(r.get("节次")) and _text(r.get("节次")) != session:
            continue   # 同一天同一班有两个大节，异常行不能串场
        existing[_text(r.get("学号"))] = r

    want: dict[str, dict] = {}
    for r in records:
        label = _bad_label(r)
        if not label:
            continue   # 公假按正常到课计，不写异常表
        want[r["id"]] = {"学号": r["id"], "姓名": r.get("name") or "", "班级": cls,
                         "考勤日期": date_full, "考勤状态": [label],
                         "备注": f"工作台采集：{label}",
                         **({"节次": session} if session else {}),
                         **({"课程": course} if course else {})}

    updates = {}
    for sid, row in want.items():
        old = existing.get(sid)
        if not old:
            continue
        diff = {}
        if _text(old.get("考勤状态")) != row["考勤状态"][0]:
            diff["考勤状态"] = row["考勤状态"]
            diff["备注"] = row["备注"]
        if session and _text(old.get("节次")) != session:
            diff["节次"] = session
        if course and _text(old.get("课程")) != course:
            diff["课程"] = course
        if diff:
            updates[old["_id"]] = diff
    creates = [row for sid, row in want.items() if sid not in existing]
    deletes = [old["_id"] for sid, old in existing.items() if sid not in want]

    if not msgs:
        msgs.append("场次无变化")
    if updates:
        ok, n = _batch(_t("att_bad"), ["+record-batch-update", "--json",
                                   json.dumps({"update_records": updates}, ensure_ascii=False)])
        if not ok:
            return False, f"异常表更新失败：{n}"
        msgs.append(f"异常更新 {len(updates)}")
    if creates:
        ok, n = _batch(_t("att_bad"), ["+record-batch-create", "--json",
                                   json.dumps({"create_records": creates}, ensure_ascii=False)])
        if not ok:
            return False, f"异常表新建失败：{n}"
        msgs.append(f"异常新建 {len(creates)}")
    for rid in deletes:
        out, n = _run(["+record-delete", "--base-token", _base(),
                       "--table-id", _t("att_bad"), "--record-id", rid, "--yes"])
        if out is None:
            return False, f"异常表清理失败：{n}"
    if deletes:
        msgs.append(f"异常清理 {len(deletes)}")
    # 同 key 的历史重复行（老版本没有节次时写重过）留一条，其余删掉
    for dup in hits[1:]:
        out, n = _run(["+record-delete", "--base-token", _base(),
                       "--table-id", _t("att_sess"), "--record-id", dup["_id"], "--yes"])
        if out is None:
            return False, f"场次表去重失败：{n}"
        msgs.append("场次去重 1")
    # 刚写过飞书，把这两个表的缓存作废，页面下一次刷新立刻看到新场次
    store.drop(f"lark:{_t("att_sess")}", f"lark:{_t("att_bad")}")
    return True, " / ".join(msgs)


def push_gongjia(date_full: str, cls: str, records: list[dict],
                 session: str = "", course: str = "") -> tuple[bool, str]:
    """把公假（状态码 12）单独登记到「公假登记表」，便于课后追溯。

    公假仍按到课计分、不进异常表；这张表只做留痕，幂等：同人同日同节只留一条，
    改回正常出勤的记录会被自动清理。
    """
    tid = _t("gj")
    if not tid:
        return True, "公假登记表未配置"
    with _push_lock():
        rows, note, _ = _rows_with_id(tid, force=True)
        if rows is None:
            return False, f"公假登记表读取失败：{note}"
        existing: dict[str, dict] = {}
        for r in rows:
            if _text(r.get("班级")) != cls or _d10(r.get("考勤日期")) != date_full:
                continue
            if session and _text(r.get("节次")) and _text(r.get("节次")) != session:
                continue
            existing[_text(r.get("学号"))] = r
        want: dict[str, dict] = {}
        for r in records:
            if r.get("signCode") != 12 and r.get("leaveCode") != 12:
                continue
            sid = str(r.get("id") or "")
            if not sid:
                continue
            want[sid] = {"姓名": r.get("name") or "", "学号": sid, "班级": cls,
                         "考勤日期": date_full, "节次": session,
                         "课程": course, "事由": "公假（状态码12）",
                         "登记时间": date_full}
        updates: dict[str, dict] = {}
        for sid, row in want.items():
            old = existing.get(sid)
            if not old:
                continue
            diff = {k: v for k, v in row.items()
                    if k not in ("学号", "考勤日期", "节次") and _text(old.get(k)) != _text(v)}
            if diff:
                updates[old["_id"]] = diff
        creates = [row for sid, row in want.items() if sid not in existing]
        deletes = [old["_id"] for sid, old in existing.items() if sid not in want]
        msgs: list[str] = []
        if updates:
            ok, n = _batch(tid, ["+record-batch-update", "--json",
                                 json.dumps({"update_records": updates}, ensure_ascii=False)])
            if not ok:
                return False, f"公假登记更新失败：{n}"
            msgs.append(f"公假更新 {len(updates)}")
        if creates:
            ok, n = _batch(tid, ["+record-batch-create", "--json",
                                 json.dumps({"create_records": creates}, ensure_ascii=False)])
            if not ok:
                return False, f"公假登记新建失败：{n}"
            msgs.append(f"公假登记 {len(creates)}")
        for rid in deletes:
            out, n = _run(["+record-delete", "--base-token", _base(),
                           "--table-id", tid, "--record-id", rid, "--yes"])
            if out is None:
                return False, f"公假登记清理失败：{n}"
        if deletes:
            msgs.append(f"公假清理 {len(deletes)}")
        store.drop(f"lark:{tid}")
        return True, " / ".join(msgs) if msgs else "公假无变化"



