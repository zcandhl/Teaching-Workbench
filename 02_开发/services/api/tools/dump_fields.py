import json, subprocess, sys

BASE = "QX4Bb9G7qa5tQNsXgWlcbi7dnsb"

def fields(table):
    r = subprocess.run(["lark-cli", "base", "+field-list", "--base-token", BASE,
                        "--table-id", table, "--as", "user", "--format", "json"],
                       capture_output=True, text=True, encoding="utf-8")
    return json.loads(r.stdout)["data"]["fields"]

for t in sys.argv[1:]:
    print("==", t)
    for f in fields(t):
        extra = ""
        if f.get("type") == "number":
            extra = " number"
        if f.get("type") == "select":
            extra = " options=" + ",".join(o.get("name", "") for o in f.get("options") or [])
        print(f.get("name"), "|", f.get("type"), "|", f.get("id"), extra)
