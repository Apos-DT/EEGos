"""CLI sidecar. No held-out labels are used before final evaluation."""
from argparse import ArgumentParser
from datetime import datetime, timezone
import hashlib
from html import escape
import json
from pathlib import Path
import platform
import shutil
import time

import numpy as np
import torch
from torch.nn.functional import nll_loss
from torch.utils.data import DataLoader, TensorDataset

from eeg_emostudio.data.seed_iv import CLASS_NAMES_ZH
from eeg_emostudio.training.metrics import compute_metrics

from .data import folds, grid, load_seed, synthetic
from .model import RMCCAAE

DOI = "https://doi.org/10.1016/j.knosys.2026.116829"
ASSUMPTIONS = [
    "使用官方预提取 de_LDS 和 eye_ 特征；不是对作者原始信号处理的逐点复现。",
    "按会话、同名 MAT、试次及窗口序号配对；窗口数不一致即停止。没有独立时间戳验证。",
    "使用近似 10–10 电极模板的方位等距投影及分片三次插值；并非作者坐标。",
    "宽度 64、2 个 ResMLP 块、隐变量 16、岭系数 0.001、编码分支权重 softmax、两分支等权概率融合均为复现假设。",
    "LOSO 按人跨全部所选会话留出；被试依赖每会话前 16 试次训练、后 8 测试；多个会话合并。论文未清楚说明会话聚合。",
    "用每折训练集统计量标准化，固定最后一轮才评估测试集，不用测试指标选 checkpoint。",
]


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def write_json(path, value):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    temp.replace(path)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def train_fold(eeg, eye, y, train, test, args, device, event):
    fit_eeg, fit_eye = eeg[train], eye[train]
    e_mu, e_sd = fit_eeg.mean(0), fit_eeg.std(0).clip(1e-6)
    m_mu, m_sd = fit_eye.mean(0), fit_eye.std(0).clip(1e-6)

    def loader(ix, shuffle):
        data = TensorDataset(torch.from_numpy(grid((eeg[ix] - e_mu) / e_sd)),
                             torch.from_numpy((eye[ix] - m_mu) / m_sd),
                             torch.from_numpy(y[ix]))
        batch = min(args.batch_size, len(ix))
        return DataLoader(data, batch_size=batch, shuffle=shuffle,
                          drop_last=shuffle and len(ix) % batch == 1)

    train_dl = loader(train, True)
    model = RMCCAAE().to(device)
    optim = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=.0005, betas=(.9, .999))
    fusion = args.variant == "fusion"
    for epoch in range(1, args.epochs + 1):
        model.train()
        sums = np.zeros(4, dtype=float)
        count = 0
        for a, b, c in train_dl:
            a, b, c = a.to(device), b.to(device), c.to(device)
            optim.zero_grad(set_to_none=True)
            if fusion:
                loss, (ce, corr, re) = model.objective(model(a, b), c)
                vals = [float(v) for v in (loss.detach(), ce, corr, re)]
            else:
                loss = nll_loss(model.eeg_only(a), c)
                vals = [float(loss.detach()), float(loss.detach()), 0., 0.]
            if not np.isfinite(vals).all():
                raise RuntimeError("训练损失非有限值")
            loss.backward()
            optim.step()
            sums += np.asarray(vals) * len(c)
            count += len(c)
        if not count:
            raise ValueError("每折至少需要两条训练样本")
        avg = (sums / count).tolist()
        event("epoch", epoch=epoch, train_loss=avg[0], classification_loss=avg[1],
              correlation=avg[2] if fusion else None, reconstruction_loss=avg[3] if fusion else None)
    model.eval()
    preds = []
    with torch.inference_mode():
        for a, b, _ in loader(test, False):
            a, b = a.to(device), b.to(device)
            scores = model(a, b)[0] if fusion else model.eeg_only(a)
            preds.append(scores.argmax(1).cpu().numpy())
    return np.concatenate(preds)


def report(out, metrics):
    h = lambda value: escape(str(value))
    caveats = "".join(f"<li>{h(item)}</li>" for item in ASSUMPTIONS)
    rows = "".join(f"<tr><td>{h(f['subject'])}</td><td>{f['n_train']}</td><td>{f['n_test']}</td>"
                   f"<td>{f['accuracy']:.2%}</td><td>{f['macro_f1']:.2%}</td></tr>" for f in metrics["folds"])
    overall = metrics["overall"]
    banner = ("合成数据 · 仅用于流程验收" if metrics["is_demo"] else
              "完整所选协议" if metrics["protocol"]["full_benchmark"] else "流程检查／子集 · 不可与论文全折成绩直接比较")
    (out / "report.html").write_text(f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<title>RMCCA-AE 实验报告</title><style>body{{font:16px system-ui;max-width:58rem;margin:2rem auto;padding:1rem;line-height:1.6}}
td,th{{padding:.25rem 1rem;border-bottom:1px solid #aaa;text-align:left}}</style>
<h1>RMCCA-AE · {h(metrics['variant'])}</h1><p><strong>{banner}</strong> · {h(metrics['setting'])}</p>
<p>逐折平均准确率 {overall['accuracy']:.2%} · 平均宏 F1 {overall['macro_f1']:.2%}
· 被试折准确率标准差 {overall['accuracy_std']:.2%}</p>
<table><thead><tr><th>被试</th><th>训练窗口</th><th>测试窗口</th><th>准确率</th><th>宏 F1</th></tr></thead>
<tbody>{rows}</tbody></table><h2>复现口径与限制</h2><ul>{caveats}</ul>
<p>论文 SEED-IV：被试依赖 92.03%，LOSO 83.24%；为原文参考值，非本次实测。</p>
<p><a href="{DOI}">论文 DOI</a> · 实验目录包含参数、数据摘要、源码快照及完整逐折指标。</p></html>""",
        encoding="utf-8")


def run(args):
    out = args.output_dir
    out.mkdir(parents=True, exist_ok=True)
    if (out / "metrics.json").exists() or (out / "timeline.jsonl").exists():
        raise FileExistsError(f"实验目录已有运行记录：{out}")
    started = time.monotonic()
    settings = {k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()}
    device = torch.device("cuda" if args.device == "auto" and torch.cuda.is_available() else
                          "cpu" if args.device == "auto" else args.device)
    if device.type == "cpu":
        torch.set_num_threads(min(4, torch.get_num_threads()))
    code_dir = out / "code"
    code_dir.mkdir()
    for filename in ("model.py", "data.py", "runner.py"):
        shutil.copyfile(Path(__file__).with_name(filename), code_dir / filename)
    meta = dict(model="rmcca-ae", external_engine="EmoStudio/RMCCA-AE-paper-reimplementation",
                dataset="synthetic-RMCCA-AE" if args.synthetic else "SEED-IV",
                source="synthetic" if args.synthetic else "real", is_demo=args.synthetic,
                modalities=["EEG", "眼动"] if args.variant == "fusion" else ["EEG"],
                fusion_strategy="DCCA + 双分支决策融合" if args.variant == "fusion" else None,
                dataset_info={"feature": "de_LDS" if not args.synthetic else "synthetic"},
                started_at=timestamp(), parameters=settings, doi=DOI, assumptions=ASSUMPTIONS,
                source_hashes={p.name: digest(p) for p in code_dir.iterdir()},
                environment={"python": platform.python_version(), "torch": str(torch.__version__),
                             "device": str(device),
                             "gpu": torch.cuda.get_device_name(device) if device.type == "cuda" else None})
    write_json(out / "run_meta.json", meta)

    def event(kind, **fields):
        row = {"event": kind, "at": timestamp(), **fields}
        with (out / "timeline.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
        write_json(out / "heartbeat.json", row)
        print(json.dumps(row, ensure_ascii=False), flush=True)

    event("run_started")
    try:
        x, eye, y, people, sess, trials, files = (
            synthetic(args.seed) if args.synthetic else load_seed(args.data_root, args.sessions))
        planned = list(folds(args.setting, people, sess, trials, args.target_subject))
        if not planned:
            raise ValueError("指定被试不在所选数据中")
        if args.max_folds:
            planned = planned[:args.max_folds]
        write_json(out / "dataset_manifest.json", {
            "source": meta["source"], "n_windows": len(y),
            "files": [{"relative_path": str(p.relative_to(args.data_root)), "bytes": p.stat().st_size,
                       "sha256": digest(p)} for p in files],
        })
        event("data_loaded", windows=len(y), planned_folds=len(planned))
        results = []

        def progress():
            write_json(out / "progress.json", {"planned_folds": len(planned), "folds": results})

        progress()
        for index, (subject, tr, te) in enumerate(planned, start=1):
            torch.manual_seed(args.seed + subject)
            name = f"S{subject:02d}"
            start = time.monotonic()
            event("fold_started", fold=index, subject=name)
            pred = train_fold(x, eye, y, tr, te, args, device,
                              lambda kind, **fields: event(kind, fold=index, subject=name, **fields))
            row = compute_metrics(y[te], pred, 4, CLASS_NAMES_ZH)
            row.update(subject=name, train_subjects=[f"S{p:02d}" for p in sorted(set(people[tr]))],
                       sessions=sorted({int(s) for s in sess[te]}),
                       n_train=len(tr), n_test=len(te), elapsed_seconds=round(time.monotonic() - start, 3))
            results.append(row)
            progress()
            event("fold_finished", fold=index, subject=name, accuracy=row["accuracy"])
        overall = {k: float(np.mean([f[k] for f in results]))
                   for k in ("accuracy", "balanced_accuracy", "macro_f1", "cohen_kappa")}
        overall["accuracy_std"] = float(np.std([f["accuracy"] for f in results]))
        overall["confusion_matrix"] = np.sum([f["confusion_matrix"] for f in results], axis=0).tolist()
        full = not args.synthetic and len(results) == 15 and sorted(args.sessions) == [1, 2, 3] and args.epochs == 30
        metrics = {"model": "rmcca-ae" if args.variant == "fusion" else "rmcca-eeg-only",
                   "variant": args.variant, "dataset": meta["dataset"], "setting": args.setting,
                   "source": meta["source"], "is_demo": args.synthetic,
                   "n_subjects": len(results), "n_samples": sum(f["n_test"] for f in results), "n_classes": 4,
                   "folds": results, "overall": overall,
                   "protocol": {"full_benchmark": full, "selection_uses_target_test_accuracy": False,
                                "aggregation": "unweighted mean over held-out subject folds",
                                "feature_source": "synthetic" if args.synthetic else "official de_LDS and eye_"}}
        report(out, metrics)
        meta.update(status="success", finished_at=timestamp(), elapsed_seconds=round(time.monotonic()-started, 3))
        write_json(out / "run_meta.json", meta)
        write_json(out / "metrics.json", metrics)
        event("run_finished")
    except Exception as exc:
        meta.update(status="failed", finished_at=timestamp(), error=str(exc))
        write_json(out / "run_meta.json", meta)
        event("failed", error=str(exc))
        raise


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--setting", choices=("loso", "subject-dependent"), default="loso")
    parser.add_argument("--variant", choices=("fusion", "eeg-only"), default="fusion")
    parser.add_argument("--sessions", type=int, nargs="+", choices=(1, 2, 3))
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--batch-size", type=int, default=50)
    parser.add_argument("--lr", type=float, default=.001)
    parser.add_argument("--target-subject", type=int, choices=range(1, 16))
    parser.add_argument("--max-folds", type=int, default=1)
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    parser.add_argument("--synthetic", action="store_true")
    args = parser.parse_args()
    args.sessions = args.sessions or ([1] if args.synthetic else [1, 2, 3])
    if args.synthetic and args.sessions != [1]:
        parser.error("合成数据仅有 Session 1")
    if not args.synthetic and args.data_root is None:
        parser.error("真实 SEED-IV 实验需要 --data-root")
    if (not 1 <= args.epochs <= 300 or not 2 <= args.batch_size <= 512 or
            not 0 <= args.max_folds <= 15 or not 0 <= args.seed <= 2**31 - 1 or
            not 0 < args.lr <= 1 or len(set(args.sessions)) != len(args.sessions)):
        parser.error("参数范围无效或会话重复")
    run(args)


if __name__ == "__main__":
    main()
