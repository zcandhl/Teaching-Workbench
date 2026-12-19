# -*- coding: utf-8 -*-
"""运行时配置：全部可用环境变量覆盖，默认值指向本机现有资料。"""

import os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
SERVICE_DIR = APP_DIR.parent

# 本地主库：放在项目文件夹下（02_开发\data），与代码同仓，方便备份和拷贝
DATA_DIR = Path(os.getenv("WORKBENCH_DATA_DIR", SERVICE_DIR.parent.parent / "data"))
DB_PATH = DATA_DIR / "workbench.db"

# ingest 写入令牌：本机采集脚本与后端约定的口令，防止局域网内被随意写入
INGEST_TOKEN = os.getenv("WORKBENCH_INGEST_TOKEN", "local-workbench")

# 学习通登录态：默认放在本机 data 目录，可用 CHAOXING_STATE 覆盖为已有 cookie 文件
CHAOXING_STATE = Path(
    os.getenv(
        "CHAOXING_STATE",
        DATA_DIR / "chaoxing_state.json",
    )
)

# 兼职实习平台（校友邦）与飞书，P4/P5 才真正接
FEISHU_WEBHOOK = os.getenv("FEISHU_WEBHOOK", "")

CORS_ORIGINS = [
    "http://localhost:5180",
    "http://127.0.0.1:5180",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
]

# 班级与课程兜底配置（当课表读不到时仍能出今日视图）
FALLBACK_CLASSES = [
    {"className": "25级计网60班", "classId": "000000000", "courseId": 100000000, "fid": 10000,
     "students": 38, "course": "路由交换技术"},
    {"className": "25级计应01班", "classId": "000000000", "courseId": 100000000, "fid": 10000,
     "students": 34, "course": "路由交换技术"},
    {"className": "25级计网01班", "classId": "000000000", "courseId": 100000000, "fid": 10000,
     "students": 32, "course": "路由交换技术"},
    {"className": "25级计网02班", "classId": "000000000", "courseId": 100000000, "fid": 10000,
     "students": 37, "course": "路由交换技术"},
    # 周六 1-8 节连排（513 数字化产业实训室二），课程号与平日 02 班不同，课程名为「交换路由技术应用」
    {"className": "25级计网02班", "classId": "000000000", "courseId": 100000000, "fid": 10000,
     "students": 37, "course": "交换路由技术应用"},
    {"className": "25级计网60班", "classId": "000000000", "courseId": 100000000, "fid": 10000,
     "students": 38, "course": "交换路由技术应用"},
]

# 作息表：学习通课表只给"第几节"，具体时间只能按本校作息换。
# 默认值是按现有课表推的常见作息，实际如有出入改这里即可（改完重启后端）。
PERIODS = {
    1: ("08:20", "09:05"),
    2: ("09:15", "10:00"),
    3: ("10:30", "11:15"),
    4: ("11:25", "12:10"),
    5: ("14:30", "15:15"),
    6: ("15:25", "16:10"),
    7: ("16:40", "17:25"),
    8: ("17:35", "18:20"),
}

# 签到开启时间＝上课前多少分钟
SIGN_LEAD_MINUTES = 25

# 本学期第 1 教学周的周一（用于首页「第几教学周」自动推算，换学期改这里）
TERM_START = os.getenv("WORKBENCH_TERM_START", "2026-08-31")

# 本地采集调度：采集时读学习通，读完立刻写飞书考勤表；不再单独做 22:00 对账。
SCHEDULE = {
    "07:00": "full",        # 当天课表 + 近期场次 + 成绩
    "07:55": "sign",        # 1-2 节 08:20 上课，建签到（无课自动跳过）
    "10:05": "sign",        # 3-4 节 10:30 上课
    "14:05": "sign",        # 5-6 节 14:30 上课
    "16:15": "sign",        # 7-8 节 16:40 上课
    "10:00": "attendance",  # 1-2 节下课时汇总并写飞书
    "12:10": "attendance",  # 3-4 节下课时汇总并写飞书
    "16:10": "attendance",  # 5-6 节下课时汇总并写飞书
    "18:20": "attendance",  # 7-8 节下课时汇总并写飞书
    "22:00": "verify",      # 课后全量校验：按学习通现状重算今天及前两天的场次（课后补签较多，故放 22:00）
}



