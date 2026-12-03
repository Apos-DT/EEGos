"""Pair official SEED-IV EEG + eye MAT files, never truncate a mismatched trial."""
from functools import lru_cache

import numpy as np
from scipy.interpolate import CloughTocher2DInterpolator
from scipy.io import loadmat

from eeg_emostudio.data.seed_iv import CHANNELS, SESSION_LABELS, subject_file


@lru_cache(maxsize=1)
def projection():
    # A schematic 10–10 montage. Project angular offsets from the vertex
    # azimuthally onto the 32×32 plane; this is not the authors' coordinate table.
    rows = ("CB1 O1 OZ O2 CB2", "PO7 PO5 PO3 POZ PO4 PO6 PO8",
            "P7 P5 P3 P1 PZ P2 P4 P6 P8", "TP7 CP5 CP3 CP1 CPZ CP2 CP4 CP6 TP8",
            "T7 C5 C3 C1 CZ C2 C4 C6 T8", "FT7 FC5 FC3 FC1 FCZ FC2 FC4 FC6 FT8",
            "F7 F5 F3 F1 FZ F2 F4 F6 F8", "AF3 AF4", "FP1 FPZ FP2")
    span = [.42, .64, .84, .98, 1., .98, .84, .32, .30]
    pos = {}
    for iy, (row, extent) in enumerate(zip(rows, span)):
        names = row.split()
        for channel, x in zip(names, np.linspace(-extent, extent, len(names))):
            y = (iy - 4) * .22
            radius = np.hypot(x, y)
            factor = np.arctan(radius) / radius if radius else 1.
            pos[channel] = (x * factor, y * factor)
    xy = np.asarray([pos[c] for c in CHANNELS])
    gx, gy = np.meshgrid(np.linspace(-.82, .82, 32), np.linspace(.82, -.82, 32))
    # Interpolation is linear in the scattered values (precompute its basis).
    basis = CloughTocher2DInterpolator(xy, np.eye(62), fill_value=0)(gx, gy)
    return basis.reshape(1024, 62).T.astype(np.float32)


def grid(x):
    return (x.transpose(0, 2, 1) @ projection()).reshape(-1, 5, 32, 32)


def load_seed(root, sessions):
    eeg, eye, labels, people, session_ids, trials = ([] for _ in range(6))
    paths = []
    for session in sessions:
        for subject in range(1, 16):
            a = subject_file(root, session, subject)
            b = root / "eye_feature_smooth" / str(session) / a.name
            if not b.is_file():
                raise FileNotFoundError(f"缺少同名眼动 MAT：{b.relative_to(root)}")
            ma, mb = loadmat(a), loadmat(b)
            paths.extend((a, b))
            for trial, label in enumerate(SESSION_LABELS[session], start=1):
                k, l = f"de_LDS{trial}", f"eye_{trial}"
                if k not in ma or l not in mb:
                    raise ValueError(f"会话 {session} 被试 {subject} 缺少 {k} 或 {l}")
                x, y = np.asarray(ma[k], dtype=np.float32), np.asarray(mb[l], dtype=np.float32)
                if (x.ndim != 3 or x.shape[0] != 62 or x.shape[2] != 5 or x.shape[1] < 1
                        or y.shape != (31, x.shape[1])):
                    raise ValueError(f"会话 {session} 被试 {subject} 试次 {trial} 窗口不匹配："
                                     f"EEG {x.shape}，眼动 {y.shape}；未截断、重采样或插补")
                if not (np.isfinite(x).all() and np.isfinite(y).all()):
                    raise ValueError(f"会话 {session} 被试 {subject} 试次 {trial} 含 NaN/Inf")
                n = x.shape[1]
                eeg.append(x.transpose(1, 0, 2))
                eye.append(y.T)
                labels.extend([label] * n)
                people.extend([subject] * n)
                session_ids.extend([session] * n)
                trials.extend([trial] * n)
    return (*[np.concatenate(a) for a in (eeg, eye)],
            *[np.asarray(a, dtype=np.int64) for a in (labels, people, session_ids, trials)], paths)


def synthetic(seed):
    rng = np.random.default_rng(seed)
    people = np.repeat(np.arange(1, 4), 24 * 2)
    trial = np.tile(np.repeat(np.arange(1, 25), 2), 3)
    session = np.ones_like(people)
    y = np.asarray(SESSION_LABELS[1])[trial - 1]
    eeg = (rng.normal(size=(len(y), 62, 5)) + (y[:, None, None] - 1.5) / 3).astype(np.float32)
    eye = (rng.normal(size=(len(y), 31)) + (y[:, None] - 1.5) / 3).astype(np.float32)
    return eeg, eye, y, people, session, trial, []


def folds(setting, people, sessions, trials, target=None):
    for subject in sorted(set(people)):
        if target is not None and subject != target:
            continue
        held = people == subject
        if setting == "loso":
            train, test = ~held, held
        elif setting == "subject-dependent":
            train, test = held & (trials <= 16), held & (trials > 16)
        else:
            raise ValueError(f"未知协议：{setting}")
        if not train.any() or not test.any():
            raise ValueError(f"被试 S{subject:02d} 缺少训练或测试样本")
        yield int(subject), np.flatnonzero(train), np.flatnonzero(test)
