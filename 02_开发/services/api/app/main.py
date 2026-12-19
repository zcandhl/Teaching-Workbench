# -*- coding: utf-8 -*-
"""教师工作台后端入口。

启动：
    python -m uvicorn app.main:app --reload --port 8000
文档：
    http://localhost:8000/docs
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import scheduler, store, teacher_auth
from app.config import CORS_ORIGINS
from app.routes import router

app = FastAPI(title="教师工作台 API", version="0.4.0")

# 免教师登录的接口：健康检查、学生端登录/本人数据/改密、内部采集（自带 X-Ingest-Token）
PUBLIC = {
    "/api/v1/health",
    "/api/v1/teacher/login",
    "/api/v1/student/login",
    "/api/v1/student/change-password",
    "/api/v1/student/me",
    "/api/v1/admin/collect",
}


@app.middleware("http")
async def _teacher_guard(request, call_next):
    path = request.url.path
    if path.startswith("/api/v1") and path not in PUBLIC:
        if not teacher_auth.user_of(request.headers.get("authorization")):
            return JSONResponse({"detail": "教师登录已失效，请重新登录"}, status_code=401)
    # 课程上下文：?course= <id> 或请求头 X-Course-Id；缺省用默认课程，老调用点行为不变
    from app import courses as course_registry

    cid = request.query_params.get("course") or request.headers.get("x-course-id") or ""
    token = course_registry.use(cid)
    try:
        return await call_next(request)
    finally:
        course_registry.reset(token)



@app.on_event("startup")
def _startup():
    """建表 + 当天首次启动自动备份 + 启动本地采集调度 + 首轮飞书同步。"""
    store.init()
    from app import courses as course_registry

    course_registry.ensure_seed()
    teacher_auth.ensure_default()
    import os
    if os.getenv("WORKBENCH_SCHEDULER", "1") != "0":
        scheduler.start()
    # 校友邦登录态保活：session cookie 不保活就必须反复登录（见 connectors/xyb.py）
    try:
        if os.getenv("WORKBENCH_KEEPALIVE", "1") != "0":
            from app.connectors import xyb as _xyb
            _xyb.keepalive_start()
    except Exception:  # noqa: BLE001
        pass
    # 启动即回源飞书默认关闭：后端拿不到豆包会话的新令牌，只会白等 10 多秒再失败。
    # 需要时置 WORKBENCH_SYNC_ON_START=1（并在同环境注入有效令牌）。
    if os.getenv("WORKBENCH_SYNC_ON_START", "0") != "0":
        import threading
        from app import sync

        def _first():           # 启动后先把本地库暖起来，页面第一次打开就是毫秒级
            import time as _t
            _t.sleep(2)
            sync.sync_all(reason="startup")
        threading.Thread(target=_first, name="sync-startup", daemon=True).start()


app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)


@app.get("/")
def root():
    return {"service": "teacher-workbench-api", "docs": "/docs", "health": "/api/v1/health"}
