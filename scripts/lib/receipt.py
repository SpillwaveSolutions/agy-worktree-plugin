"""Attach driver metadata while preserving the original worker result and bytes."""

import json
import sys
from pathlib import Path

job, vm, rc, base, out, failed = sys.argv[1:]
out = Path(out)
worker_output = out / "worker-output.json"
raw = worker_output.read_text(errors="replace") if worker_output.exists() else ""
try:
    result = json.loads(raw)
except ValueError:
    result = raw
if not isinstance(result, dict):
    result = {"output": result}
result["vm"] = vm
if failed:
    result["failed_step"] = failed
(out / "run.json").write_text(json.dumps(result) + "\n")
receipt = dict(job=job, vm=vm, exit=int(rc), base=base, run=str(out / "run.json"))
if failed:
    receipt.update(failed_step=failed, log=str(out / "driver.log"))
else:
    receipt["patch"] = str(out / "patch.diff")
print(json.dumps(receipt))
