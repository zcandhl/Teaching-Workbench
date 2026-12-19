# -*- coding: utf-8 -*-
"""P3 阶段的兜底数据。真实链路读到数据后就不再使用。"""

from app.domain import build_report_phrase

NAMES = [
    "示例学生01", "示例学生02", "示例学生03", "示例学生04", "示例学生05", "示例学生06", "示例学生07", "示例学生08",
    "示例学生09", "示例学生10", "示例学生11", "示例学生12", "示例学生13", "示例学生14", "示例学生15", "示例学生16",
    "示例学生17", "示例学生18", "示例学生19", "示例学生20", "示例学生21", "示例学生22", "示例学生23", "示例学生24",
    "示例学生25", "示例学生26", "示例学生27", "示例学生28", "示例学生29", "示例学生30", "示例学生31", "示例学生32",
    "示例学生33", "示例学生34", "示例学生35", "示例学生36", "示例学生37", "示例学生38",
]


def build_detail() -> list[dict]:
    rows = []
    for i, name in enumerate(NAMES):
        rows.append({
            "id": f"2026{10 + i:04d}",
            "name": name,
            "status": "signed",
            "signedAt": "09:32" if i % 9 == 0 else f"09:{33 + i % 20:02d}",
            "source": "chaoxing",
        })
    for r in rows:
        if r["name"] == "示例学生03":
            r.update({"status": "leave", "leaveCode": 7, "signedAt": None,
                      "source": "manual", "note": "事假 · 状态码 7"})
    return rows


TODAY_DETAIL = build_detail()

SESSIONS = [
    {"id": "S1", "label": "11-27 · 3-4 节 · 西208", "sub": "09:30 发起 · 已签 37 / 38",
     "state": "running", "class": "计网25级60班", "session": "3-4节",
     "course": "路由交换技术"},
    {"id": "S2", "label": "11-26 · 5-6 节 · 西208", "sub": "已签 36 / 38 · 迟到 2", "state": "done"},
    {"id": "S3", "label": "11-25 · 5-6 节 · 西208", "sub": "已签 35 / 38 · 请假 3", "state": "done"},
    {"id": "S4", "label": "11-24 · 5-6 节 · 西208", "sub": "登录态失效，未创建", "state": "failed"},
]

LESSONS = [
    {"id": "L-56", "start": "14:30", "end": "15:15", "period": "5-6 节 · 100 分钟",
     "className": "计网25级60班", "course": "路由交换技术",
     "room": "西208 + 计算机基础实训室三", "expected": 38, "present": 37,
     "state": "running", "remainText": "签到中 · 剩 18 分钟", "signStart": "14:00"},
    {"id": "L-78", "start": "16:40", "end": "17:25", "period": "7-8 节 · 100 分钟",
     "className": "计应25级01班", "course": "路由交换技术",
     "room": "西101 + UI/UE 设计实训室", "expected": 42, "present": 0,
     "state": "idle", "signStart": "16:10"},
]

META = {
    "dateText": "2026 年 11 月 27 日 · 星期五",
    "week": "第 13 教学周",
    "subtitle": "下一节 14:30 开始，签到 14:00 开启 · 西208 + 计算机基础实训室三",
}

METRICS = [
    {"key": "今日课时", "value": "4", "unit": "课时"},
    {"key": "本周出勤率", "value": "94.2", "unit": "%"},
    {"key": "待批周报", "value": "12", "unit": "份"},
    {"key": "自查进度", "value": "2/6", "unit": ""},
]

TODOS = [
    {"level": "h", "text": "计网25级60班 11 份岗位实习周报待批",
     "note": "本周应交 38 份 · 已批 27 份 · 逾期 2 人", "action": "去批阅", "route": "/report"},
    {"level": "m", "text": "过程性成绩 · 任务十七 尚有 8 人未录",
     "note": "计网25级01班 · 截止本周五", "action": "去登记", "route": "/score"},
    {"level": "m", "text": "专业质量监测自查材料 11-30 截止",
     "note": "缺教师企业实践证明 2 份", "action": "查进度", "route": "/build"},
    {"level": "l", "text": "第 14 周《华为堆叠与 mlog 结合配置》缺实验拓扑",
     "note": "课件、讲稿已就绪", "action": "去生成", "route": "/prep"},
]

TASKS = [{"key": "t8", "label": "任务八"}, {"key": "t10", "label": "任务十"},
         {"key": "t17", "label": "任务十七"}, {"key": "t20", "label": "任务二十"}]

SCORE_ROWS = [
    {"id": "2503010112", "name": "示例学生01", "t8": 92, "t10": 88, "t17": None, "t20": None},
    {"id": "2503010113", "name": "示例学生02", "t8": 85, "t10": 90, "t17": None, "t20": None},
    {"id": "2503010114", "name": "示例学生03", "t8": 76, "t10": 68, "t17": None, "t20": None},
    {"id": "2503010116", "name": "示例学生05", "t8": 58, "t10": 62, "t17": None, "t20": None},
    {"id": "2503010117", "name": "示例学生04", "t8": 88, "t10": 84, "t17": None, "t20": None},
    {"id": "2503010118", "name": "示例学生06", "t8": 90, "t10": None, "t17": None, "t20": None},
    {"id": "2503010119", "name": "示例学生07", "t8": 79, "t10": 83, "t17": None, "t20": None},
]

REPORTS: list[dict] = []

SAMPLE_COMMENT = ""

QUALITY = [
    {"item": "专业定位与人才培养方案", "value": 10, "state": "done", "gap": "—"},
    {"item": "师资队伍与双师比例", "value": 15, "state": "doing", "gap": "缺 2 份企业实践证明"},
    {"item": "课程体系与课程标准", "value": 20, "state": "doing", "gap": "缺 3 门课程标准"},
    {"item": "实训条件与基地建设", "value": 20, "state": "done", "gap": "—"},
    {"item": "教学质量与学生发展", "value": 20, "state": "todo", "gap": "需导出成绩与就业数据"},
    {"item": "社会服务与产教融合", "value": 15, "state": "todo", "gap": "需合作协议扫描件"},
]

PREP = [
    {"week": "第 13 周", "topic": "MSTP 协议原理与配置",
     "slides": "have", "script": "have", "topology": "doing", "exercises": "have"},
    {"week": "第 14 周", "topic": "华为堆叠与 mlog 结合配置",
     "slides": "doing", "script": "miss", "topology": "miss", "exercises": "miss"},
    {"week": "第 15 周", "topic": "最长匹配原则与路由选路",
     "slides": "miss", "script": "miss", "topology": "miss", "exercises": "miss"},
]


def today_phrase() -> str:
    return build_report_phrase(TODAY_DETAIL, "计网25级60班", "5-6节", "路由交换技术")

