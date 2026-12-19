# 写飞书凭据快照：把当前会话（豆包沙箱注入）的有效令牌落到 data/lark_env.json，
# 供常驻后端在没有令牌时兜底使用。令牌是短期的，过期后重新跑一次本脚本即可。
import json, os, time, pathlib

DATA = pathlib.Path(r"E:\doubao-workback\个人工作台\02_开发\data")
KEYS = ("DOUBAO_OFFICE_CLI_TOKEN", "DOUBAO_SANDBOX_TYPE", "DOUBAO_OFFICE_ANSWER_MESSAGE_ID",
        "DOUBAO_OFFICE_SESSION_ID", "DOUBAO_OFFICE_USER_ID")
env = {k: os.environ.get(k, "") for k in KEYS if os.environ.get(k)}
if not env.get("DOUBAO_OFFICE_CLI_TOKEN"):
    raise SystemExit("当前进程没有飞书令牌，未写入")
out = DATA / "lark_env.json"
out.write_text(json.dumps({"updated": time.time(), "env": env}, ensure_ascii=False, indent=2), "utf-8")
print("written", out, "keys", len(env))
