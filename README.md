# 教师工作台（教学数据一体化平台）

面向高职院校计算机类专业的教师工作台：把**学习通考勤、飞书多维表格、岗位实习周报（校友邦）**三条链路收进一个本地运行的桌面级 Web 应用，页面只读本地库，外部数据由"采集 → 本地落库 → 回写云端"的本地调度器完成。

> 本仓库为**脱敏开源版本**：不含任何真实学号、姓名、学校名、飞书 App Token / Table ID、学习通班级 ID、登录凭据、Cookie 与数据库文件。运行时请按下方"配置"填入自己的参数。

## 能力概览

| 模块 | 说明 |
|---|---|
| 今日视图 | 当天课表、当前节次、待办、连接状态 |
| 课堂考勤 | 签到任务镜像、逐人明细、出勤分析（KPI、近 8 场趋势、异常构成、需关注学生）、一键生成播报文本 |
| 成绩 | 实操成绩矩阵、综合成绩、课堂表现加减分，支持批量核算与导出 |
| 岗位实习周报 | 校友邦待批周志拉取、评语生成（字数/分数约束）、写回与回读核验、缺交名单与健康度 |
| 学生端 | 学生自助查看出勤与成绩（独立入口 `/student.html`） |
| 同步调度 | 本地调度器按作息表建签到、课后采集、夜间校验与全量同步 |

## 目录结构

```
01_原型/                     高保真原型与线框稿（HTML）
02_开发/
  services/api/              FastAPI 后端
    app/                     业务代码（routes / store / domain / collect / sync / scheduler …）
      connectors/            学习通、飞书(lark-cli)、校友邦、连接状态
    tools/                   一次性运维脚本
  workbench/                 Vue3 + Vite 前端
    src/                     视图、组件、Pinia store、适配层
  scripts/                   启动与运维脚本（Windows）
  tools/collector/           命令行采集入口（排障/补采）
03_文档/                     产品与运维文档
```

## 快速开始（Windows）

```powershell
# 后端
cd 02_开发\services\api
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
$env:WORKBENCH_DATA_DIR = "E:\your-data-dir"     # 数据目录（库、日志、Cookie 快照）
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 前端
cd 02_开发\workbench
npm install
npm run dev        # 开发模式 5180
npm run build      # 产物 dist/，可用 npm run preview 起 4173
```

一键启动（含后端守护与前端预览）：`02_开发\scripts\一键启动工作台.bat`

## 配置

全部通过环境变量覆盖，代码里只放占位值：

| 变量 | 作用 |
|---|---|
| `WORKBENCH_DATA_DIR` | 数据目录（`workbench.db`、日志、Cookie 快照） |
| `WORKBENCH_TERM_START` | 本学期第 1 教学周周一 |
| `WORKBENCH_DAILY_SYNC_AT` | 飞书 → 本地全量同步时刻，默认 `22:15` |
| `WORKBENCH_DAILY_SYNC` | `0` 关闭上述定时同步 |
| `WORKBENCH_ATT_SYNC` / `WORKBENCH_ATT_SYNC_AT` | 可选的"考勤单独一档"，默认关闭 |
| `WORKBENCH_SYNC_INTERVAL` | 额外按秒间隔同步，默认 `0`（关闭） |
| `FEISHU_WEBHOOK` | 飞书群机器人 Webhook（课前提醒用，可空） |
| `CHAOXING_STATE` | 学习通登录态文件路径 |
| `WORKBENCH_INGEST_TOKEN` | 采集写入令牌（本机采集脚本与后端约定） |

课程与飞书表 ID 存在本地库 `course` 表（`courses.py` 只给种子结构），首次运行请在前端"课程管理"里填入自己的 `base_token` 与 9 张表 ID。

## 设计要点

1. **页面零外网**：所有 GET 只读本地 SQLite；`/api/v1/health` 也只看本地镜像新鲜度（毫秒级）。
2. **采集与页面解耦**：学习通只在一个地方被读——采集器（`collect.py`）；采集完立即本地落库并回写飞书两张表。
3. **夜间两段式**：`22:00` 按学习通现状重算并覆盖写飞书（`verify`），`22:15` 再把飞书读回本地（`sync`），错开 15 分钟避免读到旧值。
4. **考勤口径**：公假按正常出勤计，不进异常表、不扣分；代签计入到课。
5. **短期令牌兼容**：飞书 `lark-cli` 登录态是会话级短期票，后端读不到新票时不做重试轰炸，只记一条日志并保持本地镜像可用。

## 免责与合规

- 本项目仅用于教师本人的教学事务管理；采集的数据归属原平台，请遵守学习通、飞书、校友邦的用户协议与学校规定。
- 不包含验证码破解、绕过风控等能力；涉密与个人隐私数据一律不入库不入仓。

## License

MIT
