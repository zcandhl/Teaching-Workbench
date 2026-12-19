# -*- coding: utf-8 -*-
"""校友邦（xybsyw.com）只读适配：通过已登录的专用 Chrome（CDP 9222）+ node 桥接读取周志。

不写数据、不点审批，只做读取；桥接脚本见 tools/xyb_bridge.js。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent.parent  # services/api
PROJECT_DATA = BASE.parent.parent / "data"  # 02_开发/data：数据库、浏览器配置、cookie 快照都在这
TOOLS = BASE / "tools"
BRIDGE = TOOLS / "xyb_bridge.js"


def _node() -> str:
    return shutil.which("node") or r"C:\Program Files\nodejs\node.exe"


def _run(*args: str, timeout: int = 150) -> dict:
    if not BRIDGE.exists():
        return {"ok": False, "error": f"桥接脚本缺失：{BRIDGE}"}
    env = dict(os.environ)
    env.setdefault("XYB_CDP", "http://127.0.0.1:9222")
    try:
        p = subprocess.run(
            [_node(), str(BRIDGE), *args],
            cwd=str(TOOLS),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "读取校友邦超时（浏览器可能未启动或未登录）"}
    raw = (p.stdout or "").strip().splitlines()
    if not raw:
        return {"ok": False, "error": (p.stderr or "桥接无输出").strip()[:200]}
    try:
        return json.loads(raw[-1])
    except json.JSONDecodeError:
        return {"ok": False, "error": raw[-1][:200]}


def state() -> dict:
    gate = ensure_login()
    if not gate.get("login"):
        return {"ok": False, "login": False, "browserUp": gate.get("browserUp", False),
                "error": gate.get("error", "校友邦未登录")}
    return _run("state", timeout=90)


def blogs(status: str = "wait", limit: int = 200) -> dict:
    return _run("rows", f"--status={status}", f"--max={limit}")


def blog(sid: str, week: str = "") -> dict:
    args = ["detail", f"--sid={sid}"]
    if week:
        args.append(f"--week={week}")
    return _run(*args, timeout=120)


def pending(max_items: int = 10) -> dict:
    """待批阅周志（含正文），供 AI 生成评语。"""
    if not BRIDGE.exists():
        return {"ok": False, "error": f"桥接脚本缺失：{BRIDGE}"}
    gate = ensure_login()
    if not gate.get("login"):
        return {"ok": False, "login": False, "error": gate.get("error", "校友邦未登录")}
    return _run("pending", f"--max={max_items}", timeout=280)


def approve(sid: str, score: float, comment: str, source: str = "manual", name: str = "", title: str = "") -> dict:
    """写回批阅结果（含姓名校验 + 操作记录回读核验），并落库到 xyb_review。"""
    from app import store

    script = TOOLS / "xyb_apply.js"
    if not script.exists():
        return {"ok": False, "error": f"写回脚本缺失：{script}"}
    comment = (comment or "").strip()
    if not sid or not comment:
        return {"ok": False, "error": "缺少学号或评语"}
    gate = ensure_login()
    if not gate.get("login"):
        return {"ok": False, "login": False, "error": gate.get("error", "校友邦未登录")}
    tmp = BASE / "data" / f"xyb_cmt_{sid}.txt"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(comment, encoding="utf-8")
    env = dict(os.environ)
    env.setdefault("XYB_CDP", "http://127.0.0.1:9222")
    try:
        p = subprocess.run(
            [_node(), str(script), f"--sid={sid}", f"--score={score}", f"--comment-file={tmp}"],
            cwd=str(TOOLS),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=280,
            env=env,
        )
    except subprocess.TimeoutExpired:
        res = {"ok": False, "error": "写回超时（浏览器未响应）"}
        store.add_xyb_review({"sid": sid, "name": name, "title": title, "score": score,
                              "comment": comment, "ok": False, "err": res["error"], "source": source})
        return res
    lines = [ln for ln in (p.stdout or "").strip().splitlines() if ln.strip()]
    try:
        res = json.loads(lines[-1]) if lines else {"ok": False, "error": (p.stderr or "无输出")[:200]}
    except json.JSONDecodeError:
        res = {"ok": False, "error": lines[-1][:200] if lines else "无输出"}
    store.add_xyb_review({
        "sid": sid, "name": res.get("name") or name, "title": title, "score": score,
        "comment": comment, "mode": res.get("mode"), "ok": res.get("ok"),
        "err": "" if res.get("ok") else res.get("error", ""), "source": source,
    })
    return res


def available() -> bool:
    """CDP 端口是否在线（专用 Chrome 是否在跑）。"""
    import socket

    try:
        with socket.create_connection(("127.0.0.1", 9222), timeout=1):
            return True
    except OSError:
        return False


# ---------------------------------------------------------------- 登录态（cookie 快照 + 心跳保活）
# 背景：校友邦的登录态挂在 JSESSIONID 上，它是 session cookie——Chrome 一退出就没了，
# 服务端会话闲置也会过期。所以只靠 --user-data-dir 永远记不住登录，必须主动保活。
SESSION = TOOLS / "xyb_session.js"
KEEPALIVE_CFG = PROJECT_DATA / "xyb_keepalive.json"
DEFAULT_KEEPALIVE = {"enabled": True, "intervalMin": 10, "startHour": 6, "endHour": 24}
_ka_lock = threading.Lock()
_ka = {"thread": None, "last": "", "lastAt": "", "login": False, "user": "", "error": ""}
# 登录态门禁结果缓存 60 秒：避免每次读列表都重新探一次（探一次要几秒）
_gate_cache = {"login": False, "at": 0.0, "user": ""}


def _session_run(cmd: str, timeout: int = 90) -> dict:
    if not SESSION.exists():
        return {"ok": False, "error": f"会话脚本缺失：{SESSION}"}
    env = dict(os.environ)
    env.setdefault("XYB_CDP", "http://127.0.0.1:9222")
    try:
        p = subprocess.run([_node(), str(SESSION), cmd], cwd=str(TOOLS), capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "会话检查超时（浏览器无响应）"}
    lines = [ln for ln in (p.stdout or "").strip().splitlines() if ln.strip()]
    if not lines:
        return {"ok": False, "error": (p.stderr or "无输出").strip()[:200]}
    try:
        return json.loads(lines[-1])
    except json.JSONDecodeError:
        return {"ok": False, "error": lines[-1][:200]}


def session_ping() -> dict:
    """打一次登录信息接口，判断会话是否还活着（顺带续期）。"""
    res = _session_run("ping", timeout=60)
    with _ka_lock:
        _ka["lastAt"] = time.strftime("%m-%d %H:%M")
        _ka["last"] = "ok" if res.get("login") else (res.get("msg") or res.get("error") or "未登录")
        _ka["login"] = bool(res.get("login"))
        if res.get("user"):
            _ka["user"] = res.get("user", "")
    return res


def session_check() -> dict:
    return _session_run("check", timeout=60)


def session_save() -> dict:
    return _session_run("dump", timeout=60)


def session_restore() -> dict:
    return _session_run("restore", timeout=120)


def open_browser() -> dict:
    """起专用 Chrome（9222）并打开批阅页；已在跑则只把窗口前置。"""
    res = _session_run("open", timeout=90)
    return res


# ---------------------------------------------------------------- 半自动登录（表单代填 + 人工过验证码）
# 校友邦登录页除了学校/账号/密码，还有「请依次点击【某,某,某】」的点选验证码——那是防机器人机制，
# 我们不破解。所以做成：脚本把三个字段填好、点开登录、弹出验证码，用户只需按顺序点几个字，
# 登录由页面自己完成，脚本再确认登录成功并落快照，心跳随即恢复。
LOGIN = TOOLS / "xyb_login.js"
LOGIN_CFG = PROJECT_DATA / "xyb_login.json"
_login_lock = threading.Lock()
_login = {"busy": False, "startedAt": "", "last": "", "login": False, "error": ""}
_auto_login_at = 0.0


def credentials_info() -> dict:
    """账号等非敏感信息；密码只报“有没有”，永不回传明文。"""
    try:
        cfg = json.loads(LOGIN_CFG.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        cfg = {}
    acc = str(cfg.get("account") or "")
    masked = (acc[:2] + "*" * max(0, len(acc) - 3) + acc[-1:]) if len(acc) > 3 else acc
    return {
        "saved": bool(cfg.get("pwd")),
        "school": cfg.get("school", ""),
        "account": acc,
        "accountMasked": masked,
        "savedAt": cfg.get("savedAt", ""),
    }


def credentials_save(school: str = "", account: str = "", password: str = "") -> dict:
    """保存登录凭据；密码用 Windows DPAPI 加密后落盘，换用户/换机器即失效。"""
    from . import secrets_store

    try:
        cur = json.loads(LOGIN_CFG.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        cur = {}
    school = (school or cur.get("school") or "").strip()
    account = (account or cur.get("account") or "").strip()
    if password:
        try:
            cur["pwd"] = secrets_store.protect(password)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)[:120]}
    if not cur.get("pwd"):
        return {"ok": False, "error": "缺少密码，无法保存"}
    cur.update({"school": school, "account": account,
                "savedAt": time.strftime("%Y-%m-%d %H:%M")})
    LOGIN_CFG.parent.mkdir(parents=True, exist_ok=True)
    LOGIN_CFG.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, **credentials_info()}


def credentials_clear() -> dict:
    try:
        LOGIN_CFG.unlink()
    except FileNotFoundError:
        pass
    return {"ok": True, "saved": False}


def _login_run(cmd: str, timeout: int = 240) -> dict:
    from . import secrets_store

    if not LOGIN.exists():
        return {"ok": False, "error": f"登录脚本缺失：{LOGIN}"}
    info = credentials_info()
    if not info.get("saved"):
        return {"ok": False, "needCreds": True, "error": "还没保存校友邦账号密码"}
    try:
        cfg = json.loads(LOGIN_CFG.read_text(encoding="utf-8"))
        pwd = secrets_store.unprotect(str(cfg.get("pwd") or ""))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"凭据解密失败：{str(e)[:80]}"}
    env = dict(os.environ)
    env.update({"XYB_CDP": "http://127.0.0.1:9222", "XYB_SCHOOL": info["school"],
                "XYB_USER": info["account"], "XYB_PWD": pwd})
    try:
        p = subprocess.run([_node(), str(LOGIN), cmd], cwd=str(TOOLS), capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "登录脚本超时"}
    lines = [ln for ln in (p.stdout or "").strip().splitlines() if ln.strip()]
    if not lines:
        return {"ok": False, "error": (p.stderr or "无输出").strip()[:160]}
    try:
        return json.loads(lines[-1])
    except json.JSONDecodeError:
        return {"ok": False, "error": lines[-1][:160]}


def _login_mark(ok: bool, text: str, user: str = "") -> None:
    with _login_lock:
        _login.update({"busy": False, "login": ok, "last": text,
                       "error": "" if ok else text, "startedAt": _login["startedAt"] or ""})
    with _ka_lock:
        _ka["lastAt"] = time.strftime("%m-%d %H:%M")
        _ka["last"] = text
        _ka["login"] = ok
        if user:
            _ka["user"] = user


def _login_watch(seconds: int) -> None:
    """等用户点完验证码：每 5 秒探一次登录态，成功就落快照、恢复心跳。"""
    deadline = time.time() + max(30, seconds)
    while time.time() < deadline:
        time.sleep(5)
        st = session_ping()
        if st.get("login"):
            session_save()
            _gate_cache.update({"login": True, "at": time.time(), "user": st.get("user", "")})
            _login_mark(True, "登录成功", st.get("user", ""))
            return
    _login_mark(False, "验证码未完成或登录失败")


def login_prefill(wait: int = 0) -> dict:
    """代填登录表单并点「教师登录」；wait>0 时后台等待验证码完成。"""
    global _auto_login_at
    with _login_lock:
        if _login["busy"]:
            return {"ok": False, "busy": True, "login": False, "last": _login["last"]}
        _login.update({"busy": True, "startedAt": time.strftime("%m-%d %H:%M:%S"),
                       "last": "正在代填登录表单", "error": "", "login": False})
    _auto_login_at = time.time()
    res = _login_run("fill")
    if res.get("login"):
        session_save()
        _gate_cache.update({"login": True, "at": time.time(), "user": res.get("user", "")})
        _login_mark(True, "登录成功", res.get("user", ""))
        return {**res, "login": True, "needCaptcha": False}
    if res.get("needCreds") or not res.get("ok"):
        _login_mark(False, res.get("error") or "代填失败")
        return res
    if wait:
        threading.Thread(target=_login_watch, args=(wait,), name="xyb-login-watch", daemon=True).start()
        return {**res, "watching": True, "wait": wait}
    with _login_lock:
        _login.update({"busy": False, "last": "已弹出验证码，等待人工点选"})
    return res


def login_status() -> dict:
    with _login_lock:
        return dict(_login)


def ensure_login(auto_restore: bool = True) -> dict:
    """任何校友邦操作前的统一入口：CDP 不在就起，没登录就用快照回灌，仍不行就明确报“要登录”。"""
    global _gate_cache
    now = time.time()
    if _gate_cache["login"] and now - _gate_cache["at"] < 60:
        return {"ok": True, "login": True, "browserUp": True, "user": _gate_cache["user"], "cached": True}
    if not available():
        if not open_browser().get("ok"):
            return {"ok": False, "login": False, "browserUp": False,
                    "error": "专用 Chrome 未启动（点「打开校友邦」可自动启动）"}
    st = session_ping()
    if st.get("login"):
        _gate_cache.update({"login": True, "at": now, "user": st.get("user", "")})
        return {"ok": True, "login": True, "browserUp": True, "user": st.get("user", "")}
    if auto_restore:
        r = session_restore()
        if r.get("login"):
            _gate_cache.update({"login": True, "at": time.time(), "user": ""})
            return {"ok": True, "login": True, "browserUp": True, "restored": True}
    _gate_cache.update({"login": False, "at": now, "user": ""})
    # 掉线且存过凭据：自动把登录表单填好并弹验证码，用户点几个字就能恢复（5 分钟内不重复弹）
    cred = credentials_info()
    if cred.get("saved") and time.time() - _auto_login_at > 300:
        r = login_prefill(wait=0)
        if r.get("login"):
            return {"ok": True, "login": True, "browserUp": True, "user": r.get("user", ""), "autoLogin": True}
        if r.get("needCaptcha") or r.get("watching"):
            return {"ok": False, "login": False, "browserUp": True, "needCaptcha": True,
                    "error": "登录已失效，已在浏览器里填好表单：请在验证码上按顺序点字，点完自动恢复"}
    return {"ok": False, "login": False, "browserUp": True,
            "error": "校友邦登录已失效，需要在该窗口登录一次（登录后自动记住）"}


def keepalive_config() -> dict:
    cfg = dict(DEFAULT_KEEPALIVE)
    try:
        cfg.update(json.loads(KEEPALIVE_CFG.read_text(encoding="utf-8")))
    except Exception:  # noqa: BLE001
        pass
    return cfg


def keepalive_save(cfg: dict) -> dict:
    cur = keepalive_config()
    for k in ("enabled", "intervalMin", "startHour", "endHour"):
        if k in cfg and cfg[k] is not None:
            cur[k] = cfg[k]
    cur["enabled"] = bool(cur["enabled"])
    cur["intervalMin"] = max(5, min(int(cur["intervalMin"]), 120))
    KEEPALIVE_CFG.parent.mkdir(parents=True, exist_ok=True)
    KEEPALIVE_CFG.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
    return cur


def keepalive_status() -> dict:
    cfg = keepalive_config()
    snap = PROJECT_DATA / "xyb_cookies.json"
    saved = ""
    if snap.exists():
        try:
            saved = json.loads(snap.read_text(encoding="utf-8")).get("savedAt", "")
        except Exception:  # noqa: BLE001
            saved = ""
    return {
        "enabled": cfg["enabled"], "intervalMin": cfg["intervalMin"],
        "startHour": cfg["startHour"], "endHour": cfg["endHour"],
        "running": bool(_ka["thread"] and _ka["thread"].is_alive()),
        "lastPing": _ka["lastAt"], "lastResult": _ka["last"],
        "login": bool(_ka["login"]), "user": _ka["user"], "error": _ka["error"],
        "snapshotAt": saved, "browserUp": available(),
        "creds": credentials_info(), "loginWatch": login_status(),
    }


def _keepalive_loop() -> None:
    import datetime as _dt

    while True:
        cfg = keepalive_config()
        try:
            if cfg["enabled"]:
                now = _dt.datetime.now()
                in_hours = cfg["startHour"] <= now.hour < cfg["endHour"]
                if in_hours and available():
                    res = session_ping()
                    with _ka_lock:
                        _ka["lastAt"] = now.strftime("%m-%d %H:%M")
                        _ka["last"] = "ok" if res.get("login") else (res.get("msg") or res.get("error") or "未登录")
                        _ka["login"] = bool(res.get("login"))
                        _ka["user"] = res.get("user", "")
                        _ka["error"] = "" if res.get("login") else res.get("error", "")
                    if not res.get("login"):
                        # 掉线先试图用快照续一次，失败就保持“需登录”，不反复试以免触发风控
                        r = session_restore()
                        if r.get("login"):
                            with _ka_lock:
                                _ka["last"] = "快照续期成功"
                                _ka["login"] = True
                elif not available():
                    with _ka_lock:
                        _ka["lastAt"] = now.strftime("%m-%d %H:%M")
                        _ka["last"] = "浏览器未启动"
                        _ka["login"] = False
        except Exception as e:  # noqa: BLE001
            with _ka_lock:
                _ka["last"] = f"心跳异常：{str(e)[:60]}"
        time.sleep(max(60, cfg["intervalMin"] * 60))


def keepalive_start() -> None:
    with _ka_lock:
        if _ka["thread"] and _ka["thread"].is_alive():
            return
        t = threading.Thread(target=_keepalive_loop, name="xyb-keepalive", daemon=True)
        _ka["thread"] = t
        t.start()



# ---------------------------------------------------------------- 本地镜像同步
FETCH = TOOLS / "xyb_fetch.js"
_sync_lock = threading.Lock()
_sync_running = {"id": 0, "kind": ""}


def fetch_to_db(sid: str = "", students: int = 50, max_weeks: int = 45, timeout: int = 3600) -> dict:
    """跑一次镜像抓取，把结果写进 SQLite。带节流（脚本内部限速），失败不留半截数据。"""
    from app import store

    gate = ensure_login()
    if not gate.get("login"):
        return {"ok": False, "login": False, "error": gate.get("error", "校友邦未登录（登录态已失效）")}

    # 每次用独立文件，避免脚本中途失败时读到上一次的旧结果（旧实现固定路径导致“假成功”）
    out = BASE / "data" / ("xyb_fetch_%d.json" % int(time.time()))
    args = [_node(), str(FETCH), f"--out={out}", f"--students={students}", f"--maxWeeks={max_weeks}"]
    if sid:
        args.append(f"--sid={sid}")
    env = dict(os.environ)
    env.setdefault("XYB_CDP", "http://127.0.0.1:9222")
    try:
        p = subprocess.run(args, cwd=str(TOOLS), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "抓取超时（已停止，本次不落库）"}
    if not out.exists():
        return {"ok": False, "error": (p.stderr or "抓取脚本无输出")[:200]}
    try:
        data = json.loads(out.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"抓取结果解析失败：{e}"}
    finally:
        try:
            out.unlink()
        except OSError:
            pass

    if not data.get("ok"):
        return {"ok": False, "error": (data.get("error") or "抓取失败（本次不落库）")[:200]}

    items, stu = [], []
    for s in data.get("students", []):
        stu.append({k: s.get(k) for k in ("sid", "name", "plan", "mode", "need", "submit", "pass", "back", "wait")})
        for w in s.get("weeks", []):
            items.append({**w, "sid": s.get("sid"), "name": s.get("name")})
    n = store.xyb_blog_save(items, stu)
    return {
        "ok": bool(data.get("ok")),
        "error": data.get("error", ""),
        "students": len(stu),
        "blogs": n,
        "stats": data.get("stats", {}),
    }


def sync_start(kind: str = "deep", sid: str = "", students: int = 50, max_weeks: int = 45) -> dict:
    """启动后台同步线程（同一时间只允许一个），状态落 xyb_sync 表。"""
    from app import store

    with _sync_lock:
        if _sync_running["id"]:
            return {"ok": False, "error": "已有同步任务在跑，等它结束再点", "running": True}
        latest = store.xyb_sync_latest()
        if latest and latest["status"] == "running":
            return {"ok": False, "error": "已有同步任务在跑", "running": True}
        sync_id = store.xyb_sync_start(kind)
        _sync_running["id"] = sync_id
        _sync_running["kind"] = kind

    def _job() -> None:
        try:
            res = fetch_to_db(sid=sid, students=students, max_weeks=max_weeks)
            store.xyb_sync_update(
                sync_id,
                total=res.get("blogs", 0),
                done=res.get("blogs", 0) if res.get("ok") else 0,
                failed=0 if res.get("ok") else 1,
            )
            msg = f"抓取 {res.get('students', 0)} 人 / {res.get('blogs', 0)} 篇"
            if res.get("error"):
                msg = f"{msg}；{res['error']}"
            store.xyb_sync_finish(sync_id, "done" if res.get("ok") else "failed", msg)
        except Exception as e:  # noqa: BLE001
            store.xyb_sync_finish(sync_id, "failed", f"异常：{str(e)[:180]}")
        finally:
            with _sync_lock:
                _sync_running["id"] = 0
                _sync_running["kind"] = ""

    threading.Thread(target=_job, name=f"xyb-sync-{sync_id}", daemon=True).start()
    return {"ok": True, "syncId": sync_id, "kind": kind}
