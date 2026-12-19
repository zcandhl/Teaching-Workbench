# -*- coding: utf-8 -*-
"""本地 SQLite 主库。

1. 业务表（课表 / 签到场次 / 点名明细 / 成绩）是唯一真源，按唯一键 upsert，重复写不产生脏行；
2. 行内保留一份 payload JSON，保证接口返回结构与前端契约一致；
3. cache 表只做外部系统短期缓存（飞书 3 分钟、act_map 等），可随时清空；
4. 每天首次启动自动备份，保留最近 30 份。
"""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path

from app.config import DATA_DIR, DB_PATH

DDL = """
CREATE TABLE IF NOT EXISTS lesson (
  id TEXT PRIMARY KEY, date TEXT NOT NULL, class_id TEXT, class_name TEXT,
  start TEXT, begin_no INTEGER, payload TEXT NOT NULL, source TEXT, updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lesson_date ON lesson(date);

CREATE TABLE IF NOT EXISTS session (
  id TEXT PRIMARY KEY, date TEXT NOT NULL, class_id TEXT, class_name TEXT,
  begin_no INTEGER, payload TEXT NOT NULL, source TEXT, updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_session_date ON session(date);

CREATE TABLE IF NOT EXISTS attendance_rec (
  session_id TEXT NOT NULL, student_no TEXT NOT NULL, name TEXT, status TEXT, signed_at TEXT,
  payload TEXT NOT NULL, source TEXT, updated_at REAL NOT NULL,
  PRIMARY KEY (session_id, student_no)
);

CREATE TABLE IF NOT EXISTS attendance_meta (
  session_id TEXT PRIMARY KEY, summary TEXT, phrase TEXT, note TEXT, source TEXT, updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS att_bad (
  rid TEXT NOT NULL DEFAULT '', date TEXT NOT NULL, class_name TEXT, student_no TEXT, name TEXT, status TEXT,
  payload TEXT, updated_at REAL NOT NULL,
  PRIMARY KEY (rid, date, class_name, student_no, status)
);
CREATE INDEX IF NOT EXISTS idx_att_bad_date ON att_bad(date);

CREATE TABLE IF NOT EXISTS score_student (
  course_id TEXT NOT NULL DEFAULT '', class_name TEXT NOT NULL, student_no TEXT NOT NULL,
  name TEXT, earned REAL, avg REAL, recorded INTEGER, missing INTEGER, level TEXT,
  updated_at REAL NOT NULL,
  PRIMARY KEY (course_id, class_name, student_no)
);

CREATE TABLE IF NOT EXISTS score_item (
  course_id TEXT NOT NULL DEFAULT '', class_name TEXT NOT NULL, student_no TEXT NOT NULL,
  task_key TEXT NOT NULL, value REAL,
  PRIMARY KEY (course_id, class_name, student_no, task_key)
);

CREATE TABLE IF NOT EXISTS score_task (
  course_id TEXT NOT NULL DEFAULT '', class_name TEXT NOT NULL, task_key TEXT NOT NULL,
  label TEXT, seq INTEGER,
  PRIMARY KEY (course_id, class_name, task_key)
);

CREATE TABLE IF NOT EXISTS summary_student (
  course_id TEXT NOT NULL DEFAULT '', class_name TEXT NOT NULL, student_no TEXT NOT NULL,
  name TEXT, classroom REAL, attendance REAL,
  practice REAL, project_done REAL, project_score REAL, total REAL, rank INTEGER, updated_at REAL NOT NULL,
  PRIMARY KEY (course_id, class_name, student_no)
);

CREATE TABLE IF NOT EXISTS classroom_rec (
  course_id TEXT NOT NULL DEFAULT '', class_name TEXT NOT NULL, student_no TEXT NOT NULL,
  name TEXT, day TEXT, delta REAL,
  reason TEXT, rater TEXT, updated_at REAL NOT NULL,
  PRIMARY KEY (course_id, class_name, student_no, day, reason, delta)
);

CREATE TABLE IF NOT EXISTS cache (
  key TEXT PRIMARY KEY, payload TEXT NOT NULL, updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, target TEXT, mode TEXT, rows INTEGER,
  ok INTEGER, note TEXT, at REAL NOT NULL
);

-- 学生联系方式：学号到 QQ 邮箱的映射（可从飞书列或 CSV 导入）
CREATE TABLE IF NOT EXISTS student_contact (
  student_no TEXT PRIMARY KEY, name TEXT, email TEXT, source TEXT, updated_at REAL NOT NULL
);

-- 预警发送日志：同一学生同一原因在窗口期内不重复发
CREATE TABLE IF NOT EXISTS notify_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, student_no TEXT NOT NULL, code TEXT NOT NULL,
  level TEXT, subject TEXT, ok INTEGER, err TEXT, at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notify_stu ON notify_log(student_no, code, at);

CREATE TABLE IF NOT EXISTS student_auth (
  sid TEXT PRIMARY KEY, pwd_hash TEXT NOT NULL, must_change INTEGER NOT NULL DEFAULT 1,
  is_test INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL, updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS teacher_auth (
  username TEXT PRIMARY KEY, name TEXT NOT NULL, pwd_hash TEXT NOT NULL,
  must_change INTEGER NOT NULL DEFAULT 1, created_at REAL NOT NULL, updated_at REAL NOT NULL
);

-- 课程注册表：一门课 = 一个飞书 base。base 坐标和表 ID 入库，不再写死在代码里。
-- tables / classes 为 JSON：tables={"stu":"tbl…","practice":"tbl…"}，classes=["计网25级01班",…]
CREATE TABLE IF NOT EXISTS course (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, term_id TEXT NOT NULL DEFAULT '',
  term_name TEXT NOT NULL DEFAULT '', base_token TEXT NOT NULL DEFAULT '',
  tables TEXT NOT NULL DEFAULT '{}', classes TEXT NOT NULL DEFAULT '[]',
  enabled INTEGER NOT NULL DEFAULT 1, sort INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL, updated_at REAL NOT NULL
);

-- 校友邦周志批阅记录：工作台展示与台账来源
CREATE TABLE IF NOT EXISTS xyb_review (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  sid TEXT NOT NULL, name TEXT, title TEXT, plan TEXT,
  score REAL, comment TEXT, mode TEXT, ok INTEGER, err TEXT,
  source TEXT, at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_xyb_review_at ON xyb_review(at DESC);

-- 批阅草稿：老师（或 AI）写完评语先存本地，切换/刷新页面不丢，确认后再批量写回
CREATE TABLE IF NOT EXISTS xyb_draft (
  sid TEXT NOT NULL, title TEXT NOT NULL, name TEXT, score REAL, comment TEXT NOT NULL,
  author TEXT, updated_at REAL NOT NULL,
  PRIMARY KEY (sid, title)
);
CREATE INDEX IF NOT EXISTS idx_xyb_draft_at ON xyb_draft(updated_at DESC);

-- 校友邦周志本地镜像：正文落库后页面毫秒读取，同步才回源
CREATE TABLE IF NOT EXISTS xyb_blog (
  sid TEXT NOT NULL, name TEXT, week TEXT NOT NULL, title TEXT, status TEXT,
  submitted TEXT, words INTEGER, body TEXT, metas TEXT, fp TEXT,
  fetched_at REAL NOT NULL,
  PRIMARY KEY (sid, week)
);
CREATE INDEX IF NOT EXISTS idx_xyb_blog_sid ON xyb_blog(sid);

CREATE TABLE IF NOT EXISTS xyb_student (
  sid TEXT PRIMARY KEY, name TEXT, plan TEXT, mode TEXT,
  need INTEGER, submit INTEGER, pass INTEGER, back INTEGER, wait INTEGER,
  fetched_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS xyb_sync (
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, status TEXT,
  total INTEGER DEFAULT 0, done INTEGER DEFAULT 0, failed INTEGER DEFAULT 0,
  message TEXT, started_at REAL NOT NULL, finished_at REAL
);
"""

BACKUP_KEEP = 30

def _conn() -> sqlite3.Connection:
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    # att_bad 旧版没有 rid 列（同一天同状态会被误合并），结构变了就重建，内容靠同步补
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(att_bad)").fetchall()]
        if cols and "rid" not in cols:
            conn.execute("DROP TABLE att_bad")
    except sqlite3.DatabaseError:
        pass
    conn.executescript(DDL)
    conn.commit()
    _migrate_course_scope(conn)
    return conn


# 本地库按课程隔离：这些表新增 course_id 并进主键，旧数据整体归到默认课程
SCOPED_TABLES = ("score_student", "score_item", "score_task", "summary_student", "classroom_rec")
LEGACY_COURSE = "rs-2026f"


def _migrate_course_scope(conn: sqlite3.Connection) -> None:
    """旧表没有 course_id（主键里也没有），rename → 建新表 → 回填 → 删旧表。一次性、幂等。"""
    moved = []
    for t in SCOPED_TABLES:
        try:
            cols = [r[1] for r in conn.execute(f"PRAGMA table_info({t})").fetchall()]
        except sqlite3.DatabaseError:
            cols = []
        if cols and "course_id" not in cols:
            conn.execute(f"DROP TABLE IF EXISTS _{t}_old")
            conn.execute(f"ALTER TABLE {t} RENAME TO _{t}_old")
            moved.append(t)
    if not moved:
        return
    conn.executescript(DDL)          # 按新结构重建空表
    for t in moved:
        old_cols = [r[1] for r in conn.execute(f"PRAGMA table_info(_{t}_old)").fetchall()]
        collist = ",".join(old_cols)
        conn.execute(f"INSERT OR REPLACE INTO {t} (course_id,{collist}) "
                     f"SELECT '{LEGACY_COURSE}',{collist} FROM _{t}_old")
        conn.execute(f"DROP TABLE _{t}_old")
    conn.commit()


def _course(cid: str = "") -> str:
    """课程作用域：显式传入优先；否则取当前请求上下文（后台线程落到默认课程）。"""
    if cid:
        return cid
    try:
        from app import courses

        return courses.current_id()
    except Exception:
        return LEGACY_COURSE

def init() -> None:
    with _conn():
        pass
    backup_daily()

def db_size() -> dict:
    p = Path(DB_PATH)
    if not p.exists():
        return {"path": str(p), "bytes": 0}
    return {"path": str(p), "bytes": p.stat().st_size}

def backup_daily() -> str | None:
    src = Path(DB_PATH)
    if not src.exists():
        return None
    bdir = Path(DATA_DIR) / "backup"
    bdir.mkdir(parents=True, exist_ok=True)
    dst = bdir / ("workbench-%s.db" % datetime.now().strftime("%Y%m%d"))
    if dst.exists():
        return str(dst)
    shutil.copy2(src, dst)
    for f in sorted(bdir.glob("workbench-*.db"))[:-BACKUP_KEEP]:
        try:
            f.unlink()
        except OSError:
            pass
    return str(dst)

def backup_now() -> str:
    src = Path(DB_PATH)
    bdir = Path(DATA_DIR) / "backup"
    bdir.mkdir(parents=True, exist_ok=True)
    dst = bdir / ("workbench-%s.db" % datetime.now().strftime("%Y%m%d-%H%M%S"))
    shutil.copy2(src, dst)
    return str(dst)

def log(target: str, mode: str, rows: int, ok: bool, note: str = "") -> None:
    with _conn() as conn:
        conn.execute("INSERT INTO sync_log(target, mode, rows, ok, note, at) VALUES(?,?,?,?,?,?)",
                     (target, mode, rows, 1 if ok else 0, note, time.time()))

def recent_logs(n: int = 10) -> list[dict]:
    with _conn() as conn:
        rows = conn.execute("SELECT target, mode, rows, ok, note, at FROM sync_log ORDER BY id DESC LIMIT ?",
                            (n,)).fetchall()
    return [{"target": r["target"], "mode": r["mode"], "rows": r["rows"], "ok": bool(r["ok"]),
             "note": r["note"], "at": datetime.fromtimestamp(r["at"]).strftime("%m-%d %H:%M:%S")}
            for r in rows]

def add_xyb_review(item: dict) -> int:
    with _conn() as conn:
        cur = conn.execute(
            "INSERT INTO xyb_review(sid,name,title,plan,score,comment,mode,ok,err,source,at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                item.get("sid"), item.get("name"), item.get("title"), item.get("plan"),
                item.get("score"), item.get("comment"), item.get("mode"),
                1 if item.get("ok") else 0, item.get("err") or "", item.get("source") or "manual",
                time.time(),
            ),
        )
        return int(cur.lastrowid)


def xyb_reviews(limit: int = 60, sid: str = "", offset: int = 0, kw: str = "",
                ok: bool | None = None, since: float = 0.0) -> dict:
    """批阅记录分页查询。返回 {items, total}，供工作台筛选与分页使用。"""
    where: list[str] = []
    args: list = []
    if sid:
        where.append("sid=?")
        args.append(sid)
    if kw:
        where.append("(sid LIKE ? OR name LIKE ? OR title LIKE ? OR comment LIKE ?)")
        like = f"%{kw}%"
        args += [like, like, like, like]
    if ok is not None:
        where.append("ok=?")
        args.append(1 if ok else 0)
    if since:
        where.append("at>=?")
        args.append(since)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    with _conn() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM xyb_review{clause}", tuple(args)).fetchone()[0]
        rows = conn.execute(
            f"SELECT sid,name,title,plan,score,comment,mode,ok,err,source,at FROM xyb_review{clause} "
            "ORDER BY id DESC LIMIT ? OFFSET ?",
            tuple(args) + (limit, offset),
        ).fetchall()
    items = [
        {
            "sid": r["sid"], "name": r["name"], "title": r["title"], "plan": r["plan"],
            "score": r["score"], "comment": r["comment"], "mode": r["mode"],
            "ok": bool(r["ok"]), "err": r["err"], "source": r["source"],
            "at": datetime.fromtimestamp(r["at"]).strftime("%Y-%m-%d %H:%M"),
        }
        for r in rows
    ]
    return {"items": items, "total": int(total)}


def xyb_progress() -> list[dict]:
    """按学生汇总本地批阅情况：已批篇数、平均分、最近批阅时间、失败次数。"""
    with _conn() as conn:
        rows = conn.execute(
            "SELECT sid, MAX(name) AS name, COUNT(*) AS n, "
            "SUM(CASE WHEN ok=1 THEN 1 ELSE 0 END) AS okc, "
            "AVG(CASE WHEN ok=1 THEN score END) AS avg_score, MAX(at) AS last_at "
            "FROM xyb_review GROUP BY sid"
        ).fetchall()
    out = []
    for r in rows:
        out.append({
            "sid": r["sid"], "name": r["name"] or "", "reviewed": int(r["n"] or 0),
            "okCount": int(r["okc"] or 0), "failCount": int((r["n"] or 0) - (r["okc"] or 0)),
            "avgScore": round(float(r["avg_score"]), 1) if r["avg_score"] else None,
            "lastAt": datetime.fromtimestamp(r["last_at"]).strftime("%Y-%m-%d %H:%M") if r["last_at"] else "",
        })
    out.sort(key=lambda x: x["lastAt"], reverse=True)
    return out


def xyb_draft_save(item: dict) -> None:
    sid = (item.get("sid") or "").strip()
    title = (item.get("title") or "").strip()
    comment = (item.get("comment") or "").strip()
    if not sid or not title:
        raise ValueError("缺少学号或周志标题")
    with _conn() as conn:
        if not comment:
            conn.execute("DELETE FROM xyb_draft WHERE sid=? AND title=?", (sid, title))
            return
        conn.execute(
            "INSERT INTO xyb_draft(sid,title,name,score,comment,author,updated_at) VALUES(?,?,?,?,?,?,?) "
            "ON CONFLICT(sid,title) DO UPDATE SET name=excluded.name, score=excluded.score, "
            "comment=excluded.comment, author=excluded.author, updated_at=excluded.updated_at",
            (sid, title, item.get("name") or "", item.get("score"), comment,
             item.get("author") or "teacher", time.time()),
        )


def xyb_drafts() -> list[dict]:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT sid,title,name,score,comment,author,updated_at FROM xyb_draft ORDER BY updated_at DESC"
        ).fetchall()
    return [
        {
            "sid": r["sid"], "title": r["title"], "name": r["name"], "score": r["score"],
            "comment": r["comment"], "author": r["author"],
            "updatedAt": datetime.fromtimestamp(r["updated_at"]).strftime("%Y-%m-%d %H:%M"),
        }
        for r in rows
    ]


def xyb_draft_delete(sid: str, title: str) -> None:
    with _conn() as conn:
        conn.execute("DELETE FROM xyb_draft WHERE sid=? AND title=?", (sid, title))


# ---------------------------------------------------------------- 周志镜像
def xyb_blog_save(items: list[dict], students: list[dict] | None = None) -> int:
    """把抓取结果写进镜像表：正文按 (sid, week) 覆盖；学生统计整表刷新。"""
    n = 0
    now = time.time()
    with _conn() as conn:
        for it in items:
            conn.execute(
                "INSERT INTO xyb_blog(sid,name,week,title,status,submitted,words,body,metas,fp,fetched_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(sid,week) DO UPDATE SET "
                "name=excluded.name, title=excluded.title, status=excluded.status, submitted=excluded.submitted, "
                "words=excluded.words, body=excluded.body, metas=excluded.metas, fp=excluded.fp, fetched_at=excluded.fetched_at",
                (it.get("sid"), it.get("name"), it.get("week"), it.get("title"), it.get("status"),
                 it.get("submitted"), it.get("words"), it.get("body"), it.get("metas"), it.get("fp"), now),
            )
            n += 1
        for s in (students or []):
            conn.execute(
                "INSERT INTO xyb_student(sid,name,plan,mode,need,submit,pass,back,wait,fetched_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(sid) DO UPDATE SET "
                "name=excluded.name, plan=excluded.plan, mode=excluded.mode, need=excluded.need, "
                "submit=excluded.submit, pass=excluded.pass, back=excluded.back, wait=excluded.wait, "
                "fetched_at=excluded.fetched_at",
                (s.get("sid"), s.get("name"), s.get("plan"), s.get("mode"), s.get("need"),
                 s.get("submit"), s.get("pass"), s.get("back"), s.get("wait"), now),
            )
    return n


def xyb_students() -> list[dict]:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT s.sid,s.name,s.plan,s.mode,s.need,s.submit,s.pass,s.back,s.wait,s.fetched_at,"
            " (SELECT COUNT(*) FROM xyb_blog b WHERE b.sid=s.sid) AS mirrored,"
            " (SELECT MAX(b.fetched_at) FROM xyb_blog b WHERE b.sid=s.sid) AS blog_at"
            " FROM xyb_student s ORDER BY s.sid"
        ).fetchall()
    out = []
    for r in rows:
        out.append({
            "sid": r["sid"], "name": r["name"], "plan": r["plan"], "mode": r["mode"],
            "need": r["need"], "submit": r["submit"], "pass": r["pass"], "back": r["back"], "wait": r["wait"],
            "mirrored": int(r["mirrored"] or 0),
            "fetchedAt": datetime.fromtimestamp(r["fetched_at"]).strftime("%Y-%m-%d %H:%M") if r["fetched_at"] else "",
            "blogAt": datetime.fromtimestamp(r["blog_at"]).strftime("%Y-%m-%d %H:%M") if r["blog_at"] else "",
        })
    return out


def _blog_period(metas: str) -> str:
    """从抽屉文本里抽出「关联日期：2026.12.07-2026.12.13」，也就是这篇周志对应的那一周。"""
    m = re.search(r"关联日期[:：]\s*([0-9.\-—~]+)", metas or "")
    return m.group(1) if m else ""


def xyb_blogs(sid: str = "") -> list[dict]:
    """镜像里的周志（可带某学生），评论与分数从批阅记录按标题合并。

    标题可能被平台截断或学生后来改过，所以先求完全一致，再允许前缀互相包含，
    并优先取更长的那条记录，避免串到别的周次上。
    """
    match = (
        " r.sid=b.sid AND r.ok=1 AND (r.title=b.title OR b.title LIKE r.title || '%' OR r.title LIKE b.title || '%')"
        " ORDER BY (r.title=b.title) DESC, length(r.title) DESC, r.id DESC LIMIT 1)"
    )
    sql = (
        "SELECT b.sid,b.name,b.week,b.title,b.status,b.submitted,b.words,b.body,b.metas,b.fetched_at,b.fp,"
        f" (SELECT r.comment FROM xyb_review r WHERE{match} AS comment,"
        f" (SELECT r.score FROM xyb_review r WHERE{match} AS score"
        " FROM xyb_blog b"
    )
    args: tuple = ()
    if sid:
        sql += " WHERE b.sid=?"
        args = (sid,)
    sql += " ORDER BY b.sid, b.submitted"
    with _conn() as conn:
        rows = conn.execute(sql, args).fetchall()
    out = [
        {
            "sid": r["sid"], "name": r["name"], "week": r["week"], "title": r["title"],
            "status": r["status"], "submitted": r["submitted"], "words": r["words"],
            "body": r["body"], "comment": r["comment"] or "", "score": r["score"],
            "period": _blog_period(r["metas"]),
            "fetchedAt": datetime.fromtimestamp(r["fetched_at"]).strftime("%Y-%m-%d %H:%M"),
        }
        for r in rows
    ]
    # 按「关联日期」的起始日排序，让时间轴顺着学期往前排
    out.sort(key=lambda x: (x["sid"], x["period"][:10] or "9999", x["submitted"] or ""))
    return out


def xyb_sync_start(kind: str) -> int:
    with _conn() as conn:
        cur = conn.execute(
            "INSERT INTO xyb_sync(kind,status,started_at) VALUES(?,?,?)", (kind, "running", time.time())
        )
        return int(cur.lastrowid)


def xyb_sync_update(sync_id: int, **kw) -> None:
    fields, args = [], []
    for k in ("status", "total", "done", "failed", "message"):
        if k in kw:
            fields.append(f"{k}=?")
            args.append(kw[k])
    if not fields:
        return
    with _conn() as conn:
        conn.execute(f"UPDATE xyb_sync SET {', '.join(fields)} WHERE id=?", tuple(args) + (sync_id,))


def xyb_sync_finish(sync_id: int, status: str, message: str = "") -> None:
    with _conn() as conn:
        conn.execute(
            "UPDATE xyb_sync SET status=?, message=?, finished_at=? WHERE id=?",
            (status, message, time.time(), sync_id),
        )


def xyb_sync_latest() -> dict | None:
    with _conn() as conn:
        r = conn.execute("SELECT * FROM xyb_sync ORDER BY id DESC LIMIT 1").fetchone()
    if not r:
        return None
    return {
        "id": r["id"], "kind": r["kind"], "status": r["status"],
        "total": r["total"], "done": r["done"], "failed": r["failed"], "message": r["message"],
        "startedAt": datetime.fromtimestamp(r["started_at"]).strftime("%Y-%m-%d %H:%M:%S") if r["started_at"] else "",
        "finishedAt": datetime.fromtimestamp(r["finished_at"]).strftime("%Y-%m-%d %H:%M:%S") if r["finished_at"] else "",
    }


def xyb_last_review() -> dict | None:
    """最近一条批阅记录（不管成功失败），供「批阅状态」卡片用，不依赖定时任务上报。"""
    with _conn() as conn:
        r = conn.execute(
            "SELECT sid,name,title,score,ok,source,at FROM xyb_review ORDER BY id DESC LIMIT 1"
        ).fetchone()
    if not r:
        return None
    with _conn() as conn:
        batch = conn.execute("SELECT COUNT(*) FROM xyb_review WHERE ABS(at-?)<=180", (r["at"],)).fetchone()[0]
    return {
        "sid": r["sid"], "name": r["name"], "title": r["title"], "score": r["score"],
        "ok": bool(r["ok"]), "source": r["source"], "count": int(batch or 1),
        "at": datetime.fromtimestamp(r["at"]).strftime("%Y-%m-%d %H:%M") if r["at"] else "",
    }


def xyb_last_blogs() -> dict:
    """每人最后一次提交的日期与状态，用于缺交名单。"""
    with _conn() as conn:
        rows = conn.execute(
            "SELECT b.sid, b.submitted, b.status FROM xyb_blog b "
            "JOIN (SELECT sid, MAX(submitted) AS m FROM xyb_blog GROUP BY sid) t "
            "  ON t.sid=b.sid AND t.m=b.submitted"
        ).fetchall()
    out: dict[str, dict] = {}
    for r in rows:  # 同一天两篇时取状态更靠后的一条
        cur = out.get(r["sid"])
        if not cur or (r["status"] == "back" and cur["status"] != "back"):
            out[r["sid"]] = {"last": r["submitted"] or "", "status": r["status"] or ""}
    return out


def xyb_earliest_submit() -> str:
    """镜像里最早的提交日期（yyyy.mm.dd），用来推断实习起算周。"""
    with _conn() as conn:
        r = conn.execute("SELECT MIN(submitted) FROM xyb_blog WHERE submitted<>''").fetchone()
    return (r[0] or "") if r else ""


def put(key: str, payload) -> None:
    with _conn() as conn:
        conn.execute("INSERT INTO cache(key, payload, updated_at) VALUES(?,?,?) ON CONFLICT(key) "
                     "DO UPDATE SET payload=excluded.payload, updated_at=excluded.updated_at",
                     (key, json.dumps(payload, ensure_ascii=False), time.time()))

def drop(*keys: str) -> None:
    """写完外部表后立刻作废对应缓存，下一次读取就是最新数据。"""
    with _conn() as conn:
        for k in keys:
            conn.execute("DELETE FROM cache WHERE key=?", (k,))

def get(key: str, ttl: float | None = None) -> tuple[object | None, float]:
    with _conn() as conn:
        row = conn.execute("SELECT payload, updated_at FROM cache WHERE key=?", (key,)).fetchone()
    if not row:
        return None, 0.0
    payload, updated = json.loads(row[0]), float(row[1])
    if ttl is not None and time.time() - updated > ttl:
        return None, updated
    return payload, updated

def upsert_lessons(date: str, items: list[dict], source: str = "agent") -> int:
    now = time.time()
    with _conn() as conn:
        for it in items:
            conn.execute(
                "INSERT INTO lesson(id, date, class_id, class_name, start, begin_no, payload, source, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                "date=excluded.date, class_id=excluded.class_id, class_name=excluded.class_name, "
                "start=excluded.start, begin_no=excluded.begin_no, payload=excluded.payload, "
                "source=excluded.source, updated_at=excluded.updated_at",
                (it.get("id") or "", date, str(it.get("classId") or ""), it.get("className") or "",
                 it.get("start") or "", int(it.get("beginNumber") or 0),
                 json.dumps(it, ensure_ascii=False), source, now),
            )
    log("lesson", source, len(items), True, date)
    return len(items)


def lessons(date: str, ttl: float | None = None) -> tuple[list[dict], float]:
    with _conn() as conn:
        rows = conn.execute("SELECT payload, updated_at FROM lesson WHERE date=? ORDER BY start",
                            (date,)).fetchall()
    if not rows:
        return [], 0.0
    updated = max(float(r["updated_at"]) for r in rows)
    if ttl is not None and time.time() - updated > ttl:
        return [], updated
    return [json.loads(r["payload"]) for r in rows], updated


def lesson_dates() -> list[str]:
    with _conn() as conn:
        rows = conn.execute("SELECT DISTINCT date FROM lesson ORDER BY date DESC LIMIT 30").fetchall()
    return [r["date"] for r in rows]


def upsert_sessions(items: list[dict], source: str = "agent") -> int:
    now = time.time()
    with _conn() as conn:
        for it in items:
            conn.execute(
                "INSERT INTO session(id, date, class_id, class_name, begin_no, payload, source, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                "date=excluded.date, class_id=excluded.class_id, class_name=excluded.class_name, "
                "begin_no=excluded.begin_no, payload=excluded.payload, source=excluded.source, "
                "updated_at=excluded.updated_at",
                (it.get("id") or "", it.get("date") or "", str(it.get("classId") or ""),
                 it.get("className") or "", int(it.get("beginNumber") or 0),
                 json.dumps(it, ensure_ascii=False), source, now),
            )
    log("session", source, len(items), True)
    return len(items)


def sessions(item_limit: int = 20, ttl: float | None = None) -> tuple[list[dict], float]:
    with _conn() as conn:
        rows = conn.execute("SELECT payload, updated_at FROM session ORDER BY date DESC, updated_at DESC "
                            "LIMIT ?", (item_limit,)).fetchall()
    if not rows:
        return [], 0.0
    updated = max(float(r["updated_at"]) for r in rows)
    if ttl is not None and time.time() - updated > ttl:
        return [], updated
    return [json.loads(r["payload"]) for r in rows], updated


def session_meta(session_id: str) -> dict | None:
    with _conn() as conn:
        row = conn.execute("SELECT payload FROM session WHERE id=?", (session_id,)).fetchone()
    return json.loads(row["payload"]) if row else None


def patch_session_counts(session_id: str, expected: int, present: int, abnormal: int,
                         rate: float | None = None) -> bool:
    """采集完立刻把本场的应到/实到/异常/出勤率写回本地 session 行。

    以前这些数字只来自飞书场次表镜像，课后要等 22:00 同步才更新；现在明细一采到
    就同场次就地刷新，列表与分析页当场就是最新（不再依赖回源飞书）。
    """
    now = time.time()
    with _conn() as conn:
        row = conn.execute("SELECT payload FROM session WHERE id=?", (session_id,)).fetchone()
        if not row:
            return False
        try:
            payload = json.loads(row["payload"] or "{}")
        except Exception:  # noqa: BLE001
            payload = {}
        r = rate
        if r is None:
            r = round(present * 100.0 / expected, 1) if expected else 0
        payload.update({"expected": expected, "present": present,
                        "abnormal": abnormal, "rate": r,
                        "sub": f"应到 {expected} · 实到 {present} · 异常 {abnormal}"})
        conn.execute("UPDATE session SET payload=?, updated_at=? WHERE id=?",
                     (json.dumps(payload, ensure_ascii=False), now, session_id))
    return True


def upsert_attendance(session_id: str, records: list[dict], summary: dict | None = None,
                      phrase: str | None = None, note: str = "", source: str = "agent") -> int:
    now = time.time()
    with _conn() as conn:
        for r in records:
            conn.execute(
                "INSERT INTO attendance_rec(session_id, student_no, name, status, signed_at, payload, source, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(session_id, student_no) DO UPDATE SET "
                "name=excluded.name, status=excluded.status, signed_at=excluded.signed_at, "
                "payload=excluded.payload, source=excluded.source, updated_at=excluded.updated_at",
                (session_id, r.get("id") or "", r.get("name") or "", r.get("status") or "",
                 r.get("signedAt"), json.dumps(r, ensure_ascii=False), source, now),
            )
        conn.execute(
            "INSERT INTO attendance_meta(session_id, summary, phrase, note, source, updated_at) "
            "VALUES(?,?,?,?,?,?) ON CONFLICT(session_id) DO UPDATE SET summary=excluded.summary, "
            "phrase=excluded.phrase, note=excluded.note, source=excluded.source, updated_at=excluded.updated_at",
            (session_id, json.dumps(summary or {}, ensure_ascii=False), phrase or "", note, source, now),
        )
    log("attendance", source, len(records), True, session_id)
    return len(records)


def attendance(session_id: str) -> dict | None:
    with _conn() as conn:
        recs = conn.execute("SELECT payload FROM attendance_rec WHERE session_id=? "
                            "ORDER BY status, student_no", (session_id,)).fetchall()
        meta = conn.execute("SELECT summary, phrase, note, source, updated_at FROM attendance_meta "
                            "WHERE session_id=?", (session_id,)).fetchone()
    if not recs and not meta:
        return None
    return {"records": [json.loads(r["payload"]) for r in recs],
            "summary": json.loads(meta["summary"]) if meta and meta["summary"] else None,
            "phrase": meta["phrase"] if meta else None,
            "note": meta["note"] if meta else "",
            "source": meta["source"] if meta else "db",
            "updated": float(meta["updated_at"]) if meta else 0.0}


def last_log(target: str) -> dict | None:
    """取某类操作的最后一条日志（给健康检查用，纯本地、零网络）。"""
    with _conn() as conn:
        row = conn.execute("SELECT target, mode, ok, note, at FROM sync_log "
                           "WHERE target=? ORDER BY id DESC LIMIT 1", (target,)).fetchone()
    return dict(row) if row else None


def count_log_since(target: str, mode: str, ts: float) -> int:
    with _conn() as conn:
        row = conn.execute("SELECT COUNT(*) AS n FROM sync_log WHERE target=? AND mode=? AND at>=?",
                           (target, mode, ts)).fetchone()
    return int(row["n"] or 0)


def last_lesson_at() -> float:
    """本地课表最后更新时间戳（0 表示还没有）。"""
    with _conn() as conn:
        row = conn.execute("SELECT MAX(updated_at) AS t FROM lesson").fetchone()
    try:
        return float(row["t"] or 0)
    except Exception:  # noqa: BLE001
        return 0.0


def attendance_synth(session_id: str) -> dict | None:
    """本地拼装某场点名明细：班级花名册 + 考勤异常镜像，**完全不碰飞书**。

    用途：飞书令牌过期/限流时，明细页不能因此空白。只要场次在本地库里，
    就用「花名册默认已签到 + 异常表覆盖状态」拼出名单，口径与飞书一致。
    兼容老数据：早期场次 payload 里没有 dateFull/节次，班名是「25级计网01班」这种老写法。
    """
    import re

    meta = session_meta(session_id) or {}
    with _conn() as conn:
        row = conn.execute("SELECT date, class_name FROM session WHERE id=?", (session_id,)).fetchone()
    col_cls = (row["class_name"] if row else "") or ""
    col_date = (row["date"] if row else "") or ""

    raw_cls = (meta.get("className") or col_cls or "").strip()
    ps = (meta.get("session") or "").strip()
    day10 = (meta.get("dateFull") or "").strip()[:10]
    if not day10 and col_date:
        y = time.strftime("%Y")
        day10 = f"{y}-{col_date}" if re.match(r"^\d{2}-\d{2}$", col_date) else col_date[:10]
    if not ps:
        m = re.search(r"(\d{1,2}-\d{1,2}节)", meta.get("label") or "")
        ps = m.group(1) if m else ""
    if not raw_cls or not day10:
        return None

    # 「25级计网01班」→「计网25级01班」，对齐飞书表的班名口径
    cands = [raw_cls, col_cls]
    m = re.match(r"^(\d{2}级)(.+)$", raw_cls)
    if m:
        cands.append(f"{m.group(2)}{m.group(1)}")
    cands = [c for c in dict.fromkeys(cands) if c]

    with _conn() as conn:
        people: list = []
        for c in cands:
            people = conn.execute(
                "SELECT student_no, name FROM score_student WHERE class_name=? AND student_no<>'' "
                "GROUP BY student_no ORDER BY student_no", (c,)).fetchall()
            if people:
                break
        if not people:
            for c in cands:  # 花名册没同步到的班，退到课程学生表
                people = conn.execute(
                    "SELECT student_no, name FROM summary_student WHERE class_name=? AND student_no<>'' "
                    "GROUP BY student_no ORDER BY student_no", (c,)).fetchall()
                if people:
                    break
        bads = []
        for c in cands:
            bads += conn.execute("SELECT payload FROM att_bad WHERE class_name=? AND substr(date,1,10)=?",
                                 (c, day10)).fetchall()
    if not people:
        return None
    LEAVE_CODE = {"病假": 7, "事假": 8, "公假": 12}
    bad_map: dict[str, tuple[str, str, int | None]] = {}
    for r in bads:
        try:
            p = json.loads(r["payload"])
        except Exception:  # noqa: BLE001
            continue
        if ps and (p.get("节次") or "").strip() and (p.get("节次") or "").strip() != ps:
            continue
        no = str(p.get("学号") or "")
        if not no:
            continue
        st = (p.get("考勤状态") or "").strip()
        code = LEAVE_CODE.get(st)
        if code:
            bad_map[no] = ("leave", st, code)
        elif st in ("旷课", "缺勤", "未签到"):
            bad_map[no] = ("absent", st, None)
        elif st in ("迟到", "早退"):
            bad_map[no] = ("late", st, None)
        else:
            bad_map[no] = ("leave", st or "请假", None)
    records: list[dict] = []
    for r in people:
        no, name = str(r["student_no"]), r["name"]
        st, note, code = bad_map.get(no, ("signed", "", None))
        records.append({
            "id": no, "name": name, "status": st, "leaveCode": code,
            "signedAt": None, "source": "db",
            "note": ("到课" if st == "signed" else f"{note} · 本地镜像"),
        })
    return {"records": records, "summary": None, "phrase": None,
            "note": f"本地镜像拼装（花名册 {len(records)} 人 + 异常 {len(bad_map)} 条，未读飞书）",
            "source": "db", "updated": time.time()}


def replace_att_bad(rows: list[dict]) -> int:
    """整表镜像飞书「考勤异常」表：一次全量替换，读分析时不再回源。"""
    now = time.time()
    with _conn() as conn:
        conn.execute("DELETE FROM att_bad")
        for r in rows:
            conn.execute(
                "INSERT INTO att_bad(rid, date, class_name, student_no, name, status, payload, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(rid, date, class_name, student_no, status) DO UPDATE SET "
                "name=excluded.name, payload=excluded.payload, updated_at=excluded.updated_at",
                (r.get("rid") or "", r.get("date") or "", r.get("className") or "", r.get("studentNo") or "",
                 r.get("name") or "", r.get("status") or "",
                 json.dumps(r.get("payload") or r, ensure_ascii=False), now),
            )
    log("att_bad", "sync", len(rows), True)
    return len(rows)


def read_att_bad(days: int = 30, cls: str = "") -> list[dict]:
    """区间内的考勤异常明细（日期用 YYYY-MM-DD 字符串比较）。"""
    cutoff = (datetime.now().date() - timedelta(days=days)).isoformat()
    sql = ("SELECT date, class_name, student_no, name, status, payload FROM att_bad "
           "WHERE date >= ?")
    args: list = [cutoff]
    if cls:
        sql += " AND class_name = ?"
        args.append(cls)
    with _conn() as conn:
        rows = conn.execute(sql, args).fetchall()
    return [{"date": r["date"], "className": r["class_name"], "studentNo": r["student_no"],
             "name": r["name"], "status": r["status"],
             "payload": json.loads(r["payload"]) if r["payload"] else {}} for r in rows]


def replace_scores(class_name: str, tasks: list[dict], rows: list[dict], course_id: str = "") -> int:
    cid = _course(course_id)
    now = time.time()
    with _conn() as conn:
        conn.execute("DELETE FROM score_task WHERE course_id=? AND class_name=?", (cid, class_name))
        for i, t in enumerate(tasks):
            conn.execute("INSERT OR REPLACE INTO score_task(course_id, class_name, task_key, label, seq) "
                         "VALUES(?,?,?,?,?)", (cid, class_name, t["key"], t["label"], i))
        for r in rows:
            conn.execute(
                "INSERT INTO score_student(course_id, class_name, student_no, name, earned, avg, recorded, missing, "
                "level, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(course_id, class_name, student_no) DO UPDATE SET "
                "name=excluded.name, earned=excluded.earned, avg=excluded.avg, recorded=excluded.recorded, "
                "missing=excluded.missing, level=excluded.level, updated_at=excluded.updated_at",
                (cid, class_name, r["id"], r.get("name") or "", r.get("earned"), r.get("avg"),
                 int(r.get("recorded") or 0), int(r.get("missing") or 0), r.get("level") or "", now),
            )
            for k, v in (r.get("scores") or {}).items():
                conn.execute("INSERT OR REPLACE INTO score_item(course_id, class_name, student_no, task_key, value) "
                             "VALUES(?,?,?,?,?)", (cid, class_name, r["id"], k, v))
    log("score", "lark", len(rows), True, f"{cid}/{class_name}")
    return len(rows)


def read_scores(class_name: str, course_id: str = "") -> tuple[list[dict], list[dict], float]:
    cid = _course(course_id)
    with _conn() as conn:
        tasks = conn.execute("SELECT task_key, label, seq FROM score_task WHERE course_id=? AND class_name=? "
                             "ORDER BY seq", (cid, class_name)).fetchall()
        students = conn.execute("SELECT student_no, name, earned, avg, recorded, missing, level, updated_at "
                                "FROM score_student WHERE course_id=? AND class_name=? ORDER BY student_no",
                                (cid, class_name)).fetchall()
        items = conn.execute("SELECT student_no, task_key, value FROM score_item "
                             "WHERE course_id=? AND class_name=?", (cid, class_name)).fetchall()
    if not students:
        return [], [], 0.0
    by_student: dict[str, dict] = {}
    for it in items:
        by_student.setdefault(it["student_no"], {})[it["task_key"]] = it["value"]
    rows = [{"id": s["student_no"], "name": s["name"], "className": class_name,
             "scores": by_student.get(s["student_no"], {}),
             "earned": s["earned"] or 0, "avg": s["avg"] or 0,
             "recorded": s["recorded"], "missing": s["missing"], "level": s["level"]}
            for s in students]
    task_list = [{"key": t["task_key"], "label": t["label"]} for t in tasks]
    updated = max(float(s["updated_at"]) for s in students)
    return task_list, rows, updated


def score_classes(course_id: str = "") -> list[str]:
    cid = _course(course_id)
    with _conn() as conn:
        rows = conn.execute("SELECT DISTINCT class_name FROM score_student WHERE course_id=? ORDER BY class_name",
                            (cid,)).fetchall()
    return [r["class_name"] for r in rows]


# ---------- 综合成绩（飞书学生表公式汇总） ----------
def replace_summary(class_name: str, rows: list[dict], course_id: str = "") -> int:
    """按班级整体替换综合成绩，避免飞书删人后残留旧行。"""
    cid = _course(course_id)
    now = time.time()
    with _conn() as conn:
        conn.execute("DELETE FROM summary_student WHERE course_id=? AND class_name=?", (cid, class_name))
        for r in rows:
            conn.execute(
                "INSERT OR REPLACE INTO summary_student(course_id, class_name, student_no, name, classroom, "
                "attendance, practice, project_done, project_score, total, rank, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (cid, class_name, r.get("id"), r.get("name") or "", r.get("classroom"), r.get("attendance"),
                 r.get("practice"), r.get("projectDone"), r.get("projectScore"), r.get("total"),
                 int(r.get("rank")) if r.get("rank") is not None else None, now),
            )
    log("summary", "lark", len(rows), True, f"{cid}/{class_name}")
    return len(rows)


def read_summary(class_name: str = "", course_id: str = "") -> tuple[list[dict], float]:
    cid = _course(course_id)
    with _conn() as conn:
        if class_name:
            rs = conn.execute("SELECT * FROM summary_student WHERE course_id=? AND class_name=? "
                              "ORDER BY COALESCE(total, -1) DESC, student_no", (cid, class_name)).fetchall()
        else:
            rs = conn.execute("SELECT * FROM summary_student WHERE course_id=? "
                              "ORDER BY COALESCE(total, -1) DESC, student_no", (cid,)).fetchall()
    rows = [{"id": r["student_no"], "name": r["name"], "className": r["class_name"],
             "classroom": r["classroom"], "attendance": r["attendance"], "practice": r["practice"],
             "projectDone": r["project_done"], "projectScore": r["project_score"],
             "total": r["total"], "rank": r["rank"]} for r in rs]
    updated = max((float(r["updated_at"]) for r in rs), default=0.0)
    return rows, updated


def summary_classes(course_id: str = "") -> list[str]:
    cid = _course(course_id)
    with _conn() as conn:
        rows = conn.execute("SELECT DISTINCT class_name FROM summary_student WHERE course_id=? "
                            "ORDER BY class_name", (cid,)).fetchall()
    return [r["class_name"] for r in rows]


# ---------- 课堂表现加减分明细 ----------
def replace_classroom(class_name: str, records: list[dict], course_id: str = "") -> int:
    cid = _course(course_id)
    now = time.time()
    with _conn() as conn:
        conn.execute("DELETE FROM classroom_rec WHERE course_id=? AND class_name=?", (cid, class_name))
        for r in records:
            conn.execute(
                "INSERT OR REPLACE INTO classroom_rec(course_id, class_name, student_no, name, day, delta, "
                "reason, rater, updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (cid, class_name, r.get("sid"), r.get("name") or "", r.get("date") or "",
                 r.get("delta") or 0, r.get("reason") or "", r.get("rater") or "", now),
            )
    log("classroom", "lark", len(records), True, f"{cid}/{class_name}")
    return len(records)


def read_classroom(class_name: str = "", limit: int = 80, course_id: str = "") -> tuple[list[dict], list[dict], list[dict], float]:
    """返回 (明细, 按学生聚合, 原因构成, 同步时间)。聚合逻辑在这里统一，页面不再自己算。"""
    cid = _course(course_id)
    with _conn() as conn:
        if class_name:
            rs = conn.execute("SELECT * FROM classroom_rec WHERE course_id=? AND class_name=? "
                              "ORDER BY day DESC, student_no", (cid, class_name)).fetchall()
        else:
            rs = conn.execute("SELECT * FROM classroom_rec WHERE course_id=? "
                              "ORDER BY day DESC, student_no", (cid,)).fetchall()
    records, agg, by_reason = [], {}, {}
    for r in rs:
        item = {"sid": r["student_no"], "name": r["name"], "className": r["class_name"],
                "date": r["day"], "delta": r["delta"], "reason": r["reason"] or "未注明", "total": None}
        records.append(item)
        a = agg.setdefault(r["student_no"], {"sid": r["student_no"], "name": r["name"],
                                             "className": r["class_name"], "delta": 0.0, "count": 0,
                                             "reasons": {}, "lastDate": "", "firstDate": "", "total": None})
        a["delta"] += item["delta"]
        a["count"] += 1
        rr = a["reasons"].setdefault(item["reason"], {"reason": item["reason"], "delta": 0.0, "count": 0})
        rr["delta"] += item["delta"]
        rr["count"] += 1
        d = item["date"]
        if d:
            if not a["lastDate"] or d > a["lastDate"]:
                a["lastDate"] = d
            if not a["firstDate"] or d < a["firstDate"]:
                a["firstDate"] = d
    for a in agg.values():
        for rr in a["reasons"].values():
            node = by_reason.setdefault(rr["reason"], {"reason": rr["reason"], "count": 0,
                                                       "delta": 0.0, "students": 0})
            node["count"] += rr["count"]
            node["delta"] += rr["delta"]
            node["students"] += 1
        a["reasons"] = sorted(a["reasons"].values(),
                              key=lambda x: (-x["count"], -abs(x["delta"]), x["reason"]))
    students = sorted(agg.values(), key=lambda x: (-(x["delta"] or 0), x["sid"]))
    reasons = sorted(by_reason.values(), key=lambda x: (-x["count"], x["reason"]))
    updated = max((float(r["updated_at"]) for r in rs), default=0.0)
    return records[:limit], students, reasons, updated


def classroom_classes(course_id: str = "") -> list[str]:
    cid = _course(course_id)
    with _conn() as conn:
        rows = conn.execute("SELECT DISTINCT class_name FROM classroom_rec WHERE course_id=? "
                            "ORDER BY class_name", (cid,)).fetchall()
    return [r["class_name"] for r in rows]


def task_stats(class_names: list[str], course_id: str = "") -> list[dict]:
    """实操任务完成情况：从本地镜像统计提交率/均分/及格率，不读飞书。

    分母是所选范围内学生数；任务顺序取 score_task 的 seq（同表结构一致）。
    """
    if not class_names:
        return []
    cid = _course(course_id)
    marks = ",".join("?" * len(class_names))
    args = [cid] + class_names
    with _conn() as conn:
        students = conn.execute(
            f"SELECT COUNT(*) FROM score_student WHERE course_id=? AND class_name IN ({marks})", args).fetchone()[0]
        tasks = conn.execute(
            f"SELECT task_key, MIN(label) AS label, MIN(seq) AS seq FROM score_task "
            f"WHERE course_id=? AND class_name IN ({marks}) "
            "GROUP BY task_key ORDER BY seq", args).fetchall()
        items = conn.execute(
            f"SELECT task_key, value FROM score_item WHERE course_id=? AND class_name IN ({marks}) "
            "AND value IS NOT NULL", args).fetchall()
    vals: dict[str, list[float]] = {}
    for it in items:
        vals.setdefault(it["task_key"], []).append(it["value"])
    out = []
    for t in tasks:
        v = vals.get(t["task_key"], [])
        out.append({"k": t["task_key"], "submitted": len(v),
                    "cover": round(len(v) / students * 100, 1) if students else 0.0,
                    "avg": round(sum(v) / len(v), 2) if v else 0.0,
                    "pass": round(sum(1 for x in v if x >= 60) / len(v) * 100, 1) if v else 0.0})
    return out


def student_card(sid: str, course_id: str = "") -> dict | None:
    """学生端只读卡片：本人综合分项 + 课堂表现明细 + 实操任务 + 班级参照。

    只按学号精确取本人数据，不返回其他学生姓名或成绩。
    """
    sid = (sid or "").strip()
    if not sid:
        return None
    cid = _course(course_id)
    with _conn() as conn:
        s = conn.execute("SELECT * FROM summary_student WHERE course_id=? AND student_no=? LIMIT 1",
                         (cid, sid)).fetchone()
        if not s:
            # 学生端可能落在别的课程：按学号反查一次，不影响教师按课程筛选
            other = conn.execute("SELECT course_id FROM summary_student WHERE student_no=? LIMIT 1",
                                 (sid,)).fetchone()
            if other:
                cid = other["course_id"]
                s = conn.execute("SELECT * FROM summary_student WHERE course_id=? AND student_no=? LIMIT 1",
                                 (cid, sid)).fetchone()
        if not s:
            return None
        cls = s["class_name"]
        size = conn.execute("SELECT COUNT(*) FROM summary_student WHERE course_id=? AND class_name=?",
                            (cid, cls)).fetchone()[0]
        class_avg = conn.execute(
            "SELECT AVG(total) FROM summary_student WHERE course_id=? AND class_name=? AND total IS NOT NULL",
            (cid, cls)).fetchone()[0]
        ahead = conn.execute(
            "SELECT COUNT(*) FROM summary_student WHERE course_id=? AND class_name=? "
            "AND COALESCE(total, -1) > COALESCE(?, -1)", (cid, cls, s["total"])).fetchone()[0]
        recs = conn.execute("SELECT day, delta, reason FROM classroom_rec "
                            "WHERE course_id=? AND class_name=? AND student_no=? ORDER BY day",
                            (cid, cls, sid)).fetchall()
        tasks = conn.execute("SELECT task_key FROM score_task WHERE course_id=? AND class_name=? ORDER BY seq",
                             (cid, cls)).fetchall()
        vals = {r["task_key"]: r["value"] for r in conn.execute(
            "SELECT task_key, value FROM score_item WHERE course_id=? AND class_name=? AND student_no=?",
            (cid, cls, sid))}

    reasons: dict[str, dict] = {}
    c_total, c_count, last_day = 0.0, 0, ""
    for r in recs:
        reason = r["reason"] or "未注明"
        node = reasons.setdefault(reason, {"reason": reason, "count": 0, "delta": 0.0})
        node["count"] += 1
        node["delta"] += (r["delta"] or 0)
        c_total += (r["delta"] or 0)
        c_count += 1
        if r["day"] and r["day"] > last_day:
            last_day = r["day"]

    prac = [{"label": t["task_key"], "value": vals.get(t["task_key"])} for t in tasks]
    recorded = sum(1 for p in prac if p["value"] is not None)
    return {
        "student": {"sid": sid, "name": s["name"], "className": cls},
        "summary": {
            "classroom": s["classroom"], "attendance": s["attendance"], "practice": s["practice"],
            "projectDone": s["project_done"], "projectScore": s["project_score"],
            "total": s["total"], "rank": s["rank"],
        },
        "classroom": {"count": c_count, "delta": round(c_total, 2), "lastDate": last_day,
                      "reasons": sorted(reasons.values(), key=lambda x: (-x["count"], -abs(x["delta"])))},
        "practice": {"tasks": prac, "recorded": recorded, "missing": len(prac) - recorded},
        "peers": {"size": size, "classAvg": round(class_avg, 2) if class_avg is not None else None,
                  "rankInClass": (ahead + 1) if s["total"] is not None else None},
        "updatedAt": float(s["updated_at"]),
    }


def class_sizes(course_id: str = "") -> dict[str, int]:
    """各班在册人数（取学生表，而不是场次里的应到，二者偶有不一致）。"""
    cid = _course(course_id)
    with _conn() as conn:
        rows = conn.execute("SELECT class_name, COUNT(*) AS n FROM summary_student WHERE course_id=? "
                            "GROUP BY class_name", (cid,)).fetchall()
    return {r["class_name"]: r["n"] for r in rows}


def all_students(course_id: str = "") -> list[dict]:
    """全部学生的综合成绩行（预警扫描用，一次取完，避免逐人查库）。"""
    cid = _course(course_id)
    with _conn() as conn:
        rows = conn.execute("SELECT student_no, name, class_name, classroom, total, practice, attendance, "
                            "project_done, project_score, rank FROM summary_student WHERE course_id=?",
                            (cid,)).fetchall()
    return [dict(r) for r in rows]


def student_absent_count(sid: str) -> dict:
    """本人考勤异常次数：缺勤(absent) 与迟到(late) 分开统计，公假(leave)按正常出勤不计。"""
    with _conn() as conn:
        rows = conn.execute("SELECT status, COUNT(*) AS n FROM attendance_rec "
                            "WHERE student_no=? GROUP BY status", (sid,)).fetchall()
    stat = {r["status"]: r["n"] for r in rows}
    return {"absent": stat.get("absent", 0), "late": stat.get("late", 0),
            "abnormal": stat.get("absent", 0) + stat.get("late", 0)}


def upsert_contacts(rows: list[dict], source: str = "import") -> int:
    """写入学号-邮箱映射；返回有效邮箱条数。"""
    now = time.time()
    n = 0
    with _conn() as conn:
        for r in rows:
            sid = str(r.get("sid") or r.get("student_no") or "").strip()
            mail = str(r.get("email") or "").strip()
            if not sid or "@" not in mail:
                continue
            conn.execute("INSERT INTO student_contact (student_no, name, email, source, updated_at) "
                         "VALUES (?,?,?,?,?) ON CONFLICT(student_no) DO UPDATE SET "
                         "name=excluded.name, email=excluded.email, source=excluded.source, "
                         "updated_at=excluded.updated_at",
                         (sid, str(r.get("name") or "").strip(), mail, source, now))
            n += 1
    return n


def contact_map() -> dict[str, str]:
    with _conn() as conn:
        rows = conn.execute("SELECT student_no, email FROM student_contact").fetchall()
    return {r["student_no"]: r["email"] for r in rows}


def contact_stats(course_id: str = "") -> dict:
    """邮箱覆盖率：全班多少人、多少人已有邮箱、哪些班缺口最大。"""
    cid = _course(course_id)
    with _conn() as conn:
        total = conn.execute("SELECT COUNT(*) FROM summary_student WHERE course_id=?", (cid,)).fetchone()[0]
        have = conn.execute("SELECT COUNT(*) FROM summary_student s JOIN student_contact c "
                            "ON c.student_no = s.student_no AND instr(c.email,'@')>0 "
                            "WHERE s.course_id=?", (cid,)).fetchone()[0]
        by_cls = conn.execute(
            "SELECT s.class_name AS cls, COUNT(*) AS total, "
            "SUM(CASE WHEN c.email LIKE '%@%' THEN 1 ELSE 0 END) AS have "
            "FROM summary_student s LEFT JOIN student_contact c ON c.student_no = s.student_no "
            "WHERE s.course_id=? GROUP BY s.class_name ORDER BY s.class_name", (cid,)).fetchall()
    return {"total": total, "withEmail": have, "missing": total - have,
            "classes": [dict(r) for r in by_cls]}


def alert_recent(sid: str, code: str, days: int = 7) -> bool:
    """同一学生同一预警原因，窗口期内是否已发过。"""
    with _conn() as conn:
        row = conn.execute("SELECT 1 FROM notify_log WHERE student_no=? AND code=? AND ok=1 "
                           "AND at > ? LIMIT 1", (sid, code, time.time() - days * 86400)).fetchone()
    return bool(row)


def log_alert(sid: str, code: str, level: str, subject: str, ok: bool, err: str = "") -> None:
    with _conn() as conn:
        conn.execute("INSERT INTO notify_log (student_no, code, level, subject, ok, err, at) "
                     "VALUES (?,?,?,?,?,?,?)",
                     (sid, code, level, subject[:120], 1 if ok else 0, err[:200], time.time()))


def alert_logs(n: int = 30) -> list[dict]:
    with _conn() as conn:
        rows = conn.execute("SELECT * FROM notify_log ORDER BY at DESC LIMIT ?", (n,)).fetchall()
    return [dict(r) for r in rows]


def sync_state() -> dict:
    with _conn() as conn:
        lr = conn.execute("SELECT MAX(updated_at) FROM lesson").fetchone()[0]
        sr = conn.execute("SELECT MAX(updated_at) FROM session").fetchone()[0]
        ar = conn.execute("SELECT MAX(updated_at) FROM attendance_meta").fetchone()[0]
        cr = conn.execute("SELECT MAX(updated_at) FROM score_student").fetchone()[0]
    def fmt(t):
        return datetime.fromtimestamp(t).strftime("%m-%d %H:%M") if t else None
    return {"lessons": fmt(lr), "sessions": fmt(sr), "attendance": fmt(ar), "scores": fmt(cr),
            "logs": recent_logs(5), "db": db_size()}


# ---------- 学生端账号（学号 + 密码） ----------
def auth_get(sid: str) -> dict | None:
    with _conn() as conn:
        row = conn.execute("SELECT * FROM student_auth WHERE sid=?", ((sid or "").strip(),)).fetchone()
    return dict(row) if row else None


def auth_save(sid: str, pwd_hash: str, must_change: int, is_test: int = 0) -> None:
    now = time.time()
    with _conn() as conn:
        conn.execute("INSERT INTO student_auth (sid, pwd_hash, must_change, is_test, created_at, updated_at) "
                     "VALUES (?,?,?,?,?,?) ON CONFLICT(sid) DO UPDATE SET pwd_hash=excluded.pwd_hash, "
                     "must_change=excluded.must_change, is_test=excluded.is_test, updated_at=excluded.updated_at",
                     ((sid or "").strip(), pwd_hash, int(must_change), int(is_test), now, now))


def auth_accounts(cls: str = "", course_id: str = "") -> list[dict]:
    """教师端账号台账：每个学生 + 测试账号，标注未初始化 / 初始密码 / 已改密。"""
    cid = _course(course_id)
    with _conn() as conn:
        rows = conn.execute(
            "SELECT s.student_no AS sid, s.name, s.class_name AS cls, "
            "a.sid AS auth_sid, a.must_change, a.is_test, a.updated_at "
            "FROM summary_student s LEFT JOIN student_auth a ON a.sid = s.student_no "
            "WHERE s.course_id=? ORDER BY s.class_name, s.student_no", (cid,)).fetchall()
    out = []
    for r in rows:
        if cls and r["cls"] != cls:
            continue
        if not r["auth_sid"]:
            state = "none"
        elif r["must_change"]:
            state = "init"
        else:
            state = "changed"
        out.append({"sid": r["sid"], "name": r["name"], "className": r["cls"], "state": state,
                    "isTest": False, "updatedAt": r["updated_at"]})
    with _conn() as conn:
        t = conn.execute("SELECT * FROM student_auth WHERE is_test=1 LIMIT 1").fetchone()
    if t:
        out.append({"sid": t["sid"], "name": "测试账号", "className": "调试用", "state":
                    "init" if t["must_change"] else "changed", "isTest": True, "updatedAt": t["updated_at"]})
    return out


def auth_stats() -> dict:
    accts = auth_accounts()
    return {"total": len([a for a in accts if not a["isTest"]]),
            "none": sum(1 for a in accts if a["state"] == "none" and not a["isTest"]),
            "init": sum(1 for a in accts if a["state"] == "init" and not a["isTest"]),
            "changed": sum(1 for a in accts if a["state"] == "changed" and not a["isTest"])}


def auth_init_many(rows: list[dict], pwd_hash: str) -> int:
    """批量初始化（只处理尚未建账号的学生，不覆盖学生已改的密码）。"""
    now = time.time()
    n = 0
    with _conn() as conn:
        existing = {r[0] for r in conn.execute("SELECT sid FROM student_auth").fetchall()}
        for r in rows:
            sid = str(r.get("student_no") or r.get("sid") or "").strip()
            if not sid or sid in existing:
                continue
            conn.execute("INSERT INTO student_auth (sid, pwd_hash, must_change, is_test, created_at, updated_at) "
                         "VALUES (?,?,1,0,?,?)", (sid, pwd_hash, now, now))
            n += 1
    return n


def test_card() -> dict | None:
    """测试账号卡片：借用一名真实学生的成绩结构，身份替换为测试账号。"""
    cid = _course()
    with _conn() as conn:
        row = conn.execute("SELECT student_no FROM summary_student WHERE course_id=? AND total IS NOT NULL "
                           "ORDER BY total DESC LIMIT 1", (cid,)).fetchone()
    if not row:
        return None
    card = student_card(row["student_no"], cid)
    if not card:
        return None
    card["student"] = {"sid": "TEST001", "name": "测试同学", "className": card["student"]["className"]}
    return card


# ---------- 教师账号（身份校验） ----------
def teacher_get(username: str) -> dict | None:
    with _conn() as conn:
        row = conn.execute("SELECT * FROM teacher_auth WHERE username=?", ((username or "").strip(),)).fetchone()
    return dict(row) if row else None


def teacher_save(username: str, name: str, pwd_hash: str, must_change: int = 0) -> None:
    now = time.time()
    with _conn() as conn:
        conn.execute("INSERT INTO teacher_auth (username, name, pwd_hash, must_change, created_at, updated_at) "
                     "VALUES (?,?,?,?,?,?) ON CONFLICT(username) DO UPDATE SET name=excluded.name, "
                     "pwd_hash=excluded.pwd_hash, must_change=excluded.must_change, updated_at=excluded.updated_at",
                     (username.strip(), name, pwd_hash, int(must_change), now, now))


def teacher_count() -> int:
    with _conn() as conn:
        return conn.execute("SELECT COUNT(*) FROM teacher_auth").fetchone()[0]


# ---------- 课程注册表（多课程 / 多学期） ----------
def course_all() -> list[dict]:
    with _conn() as conn:
        rows = conn.execute("SELECT * FROM course ORDER BY sort, name").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["tables"] = json.loads(d.get("tables") or "{}")
        except Exception:
            d["tables"] = {}
        try:
            d["classes"] = json.loads(d.get("classes") or "[]")
        except Exception:
            d["classes"] = []
        d["enabled"] = bool(d.get("enabled"))
        out.append(d)
    return out


def course_get(cid: str) -> dict | None:
    cid = (cid or "").strip()
    if not cid:
        return None
    return next((c for c in course_all() if c["id"] == cid), None)


def course_save(item: dict) -> dict:
    cid = (item.get("id") or "").strip()
    if not cid:
        raise ValueError("缺少课程 id")
    now = time.time()
    tables = item.get("tables") or {}
    classes = item.get("classes") or []
    with _conn() as conn:
        existed = conn.execute("SELECT created_at FROM course WHERE id=?", (cid,)).fetchone()
        created = existed["created_at"] if existed else now
        conn.execute(
            "INSERT INTO course (id, name, term_id, term_name, base_token, tables, classes, enabled, sort, "
            "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
            "name=excluded.name, term_id=excluded.term_id, term_name=excluded.term_name, "
            "base_token=excluded.base_token, tables=excluded.tables, classes=excluded.classes, "
            "enabled=excluded.enabled, sort=excluded.sort, updated_at=excluded.updated_at",
            (cid, item.get("name") or cid, item.get("term_id") or "", item.get("term_name") or "",
             item.get("base_token") or "", json.dumps(tables, ensure_ascii=False),
             json.dumps(classes, ensure_ascii=False), 1 if item.get("enabled", True) else 0,
             int(item.get("sort") or 0), created, now),
        )
    return course_get(cid) or {}


def course_delete(cid: str) -> bool:
    with _conn() as conn:
        cur = conn.execute("DELETE FROM course WHERE id=?", ((cid or "").strip(),))
        return cur.rowcount > 0
