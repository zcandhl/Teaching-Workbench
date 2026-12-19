import sqlite3
from pathlib import Path
DB = Path(__file__).resolve().parents[1] / "data" / "workbench.db"
c = sqlite3.connect(str(DB))
for r in c.execute("select class_name, task_key, label, seq from score_task order by class_name, seq limit 8"):
    print(r)
