"""Launch the paper-derived RMCCA-AE engine in an independent process."""
import json
import os
from datetime import datetime
from pathlib import Path
import subprocess
import sys

from ..config import EXPERIMENTS_DIR, SEED_IV_DIR
from ..jobs import manager


def run_rmcca(job, params):
    variant = params["variant"]
    run_id = f"{datetime.now():%Y%m%d-%H%M%S}_rmcca_{params['setting']}_{job.id}"
    output = EXPERIMENTS_DIR / run_id
    output.mkdir(parents=True, exist_ok=False)
    interpreter = os.environ.get("EEG_RMCCA_PYTHON") or sys.executable
    command = [interpreter, "-m", "webapp.integrations.rmcca_engine.runner",
               "--data-root", str(SEED_IV_DIR), "--output-dir", str(output),
               "--sessions", *map(str, [1] if params["synthetic"] else [params["session"]] if params["session"] else [1, 2, 3])]
    for key in ("variant", "setting", "epochs", "seed", "max_folds", "batch_size", "lr", "device"):
        command += [f"--{key.replace('_', '-')}", str(params[key])]
    if params["target_subject"]:
        command += ["--target-subject", str(int(params["target_subject"][1:]))]
    if params["synthetic"]:
        command.append("--synthetic")
    manager.log(job, f"RMCCA-AE · {variant} · 独立训练进程")
    with subprocess.Popen(
        command, cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"},
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
    ) as process:
        manager.bind_process(job, process.pid, output)
        with (output / "training.log").open("w", encoding="utf-8", buffering=1) as log:
            for line in process.stdout:
                log.write(line)
                manager.log(job, line)
        code = process.wait()
    if code:
        raise RuntimeError(f"RMCCA-AE 退出码 {code}。请查看任务日志，检查数据配对或 EEG_RMCCA_PYTHON。")
    metrics = json.loads((output / "metrics.json").read_text(encoding="utf-8"))
    return {"kind": "external_reproduction", "metrics": metrics, "run_id": run_id,
            "output": str(output), "experiment_url": "/experiments"}
