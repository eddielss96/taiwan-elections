"""依固定順序重建整個資料庫：zip 匯入 -> 中選會 JSON 匯入 -> 對照表 -> 驗證。"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
STEPS = [["ingest.py"], ["ingest_cec.py", "--year", "2026"], ["build_dims.py"], ["verify.py"]]
for step in STEPS:
    print(">>", *step, flush=True)
    r = subprocess.run([sys.executable, str(HERE / step[0]), *step[1:]])
    if r.returncode:
        sys.exit(r.returncode)
