"""Read-only, dataset-specific views over externally configured source files."""
from __future__ import annotations

import base64
import csv
import json
import re
import math
from threading import BoundedSemaphore
from collections import Counter
from functools import lru_cache
from pathlib import Path

from . import dataset_catalog as catalog

_MAT_READ_SLOTS = BoundedSemaphore(2)

MEDIA = {'.mp4', '.wav', '.avi', '.mp3', '.webm', '.ogg', '.flac', '.mov'}
TEXT = {'.txt', '.csv', '.tsv', '.json', '.eaf', '.xml', '.annotation'}
SEED_KINDS = {'eeg_raw_data': '原始 EEG', 'eeg_feature_smooth': 'EEG 特征',
              'eye_raw_data': '原始眼动', 'eye_feature_smooth': '眼动特征'}
DESCRIPTIONS = {
    'meld': '按划分与对话查看发言、情绪和情感倾向，播放对应视频。',
    'emorynlp': '按划分、剧集与场景阅读多方对话。当前版本为文本标注。',
    'iemocap': '按会话和对话查看转写、情绪及 V/A/D 评分，试听语音片段。',
    'seed-iv': '按会话、被试与数据类型查看 MAT 文件、试次变量及数值预览。',
    'noxi': '按会话浏览音视频与标注文件；取得授权并导入数据后可查看内容。',
}


def source(source_id):
    item = next((s for s in catalog.SOURCES if s['id'] == source_id), None)
    if item is None:
        raise FileNotFoundError('数据集不存在')
    return item


def root_for(source_id):
    source(source_id)
    root = catalog.SEED_IV_DIR if source_id == 'seed-iv' else catalog.EXTERNAL_DATA_DIR / source_id / 'raw'
    return root.resolve()


def _safe(root, path):
    path = path.resolve()
    return (path.is_relative_to(root.resolve()) and path.is_file()
            and all(not part.startswith('.') for part in path.relative_to(root.resolve()).parts))


def _key(value):
    return base64.urlsafe_b64encode(value.encode()).decode().rstrip('=')


def file_for(source_id, token, suffixes):
    root = root_for(source_id)
    try:
        if len(token) > 2048:
            raise ValueError()
        relative = base64.b64decode(token + '=' * (-len(token) % 4), altchars=b'-_', validate=True).decode()
        path = root / relative
        if Path(relative).is_absolute() or '..' in Path(relative).parts or not _safe(root, path):
            raise ValueError()
        if path.suffix.lower() not in suffixes:
            raise ValueError()
    except (ValueError, UnicodeError):
        raise FileNotFoundError('文件不存在或不支持预览') from None
    return path.resolve()


def _asset(root, path, label):
    if not _safe(root, path):
        return None
    ext = path.suffix.lower()
    kind = 'audio' if ext in {'.wav', '.mp3', '.flac', '.ogg'} else 'video' if ext in MEDIA else 'text'
    return {'label': label, 'kind': kind, 'token': _key(path.relative_to(root).as_posix()), 'format': ext[1:]}


def _annotation_files(source_id, root):
    if source_id == 'meld':
        return [root / 'annotations' / f'{s}_sent_emo.csv' for s in ('train', 'dev', 'test')]
    if source_id == 'emorynlp':
        return sorted(root.glob('emotion-detection-*/json/emotion-detection-*.json'))
    if source_id == 'iemocap':
        return sorted(root.glob('IEMOCAP_full_release/Session*/dialog/EmoEvaluation/Ses*.txt')) + sorted(root.glob('IEMOCAP_full_release/Session*/dialog/transcriptions/Ses*.txt'))
    if source_id == 'seed-iv':
        return sorted(p for kind in SEED_KINDS for p in (root / kind).glob('*/*.mat'))
    return sorted(p for p in root.rglob('*') if p.suffix.lower() in MEDIA | TEXT) if root.is_dir() else []


def _signature(source_id, root):
    return tuple((p.relative_to(root).as_posix(), p.stat().st_mtime_ns, p.stat().st_size)
                 for p in _annotation_files(source_id, root) if _safe(root, p))


def _row(identifier, partition, group, speaker='', text='', emotion='', **extra):
    return dict(id=identifier, partition=partition, group=group, speaker=speaker, text=text,
                emotion=emotion, details={}, **extra)


@lru_cache(maxsize=12)
def _index(source_id, root_text, signature):
    root = Path(root_text)
    rows = []
    files = [root / p for p, _, _ in signature]
    if source_id == 'meld':
        for path in files:
            split = path.name.split('_')[0]
            with path.open(encoding='utf-8-sig', newline='') as f:
                for r in csv.DictReader(f):
                    did, uid = r['Dialogue_ID'], r['Utterance_ID']
                    row = _row(f'{split}:dia{did}_utt{uid}', split, f'dia{did}', r.get('Speaker', ''),
                               r.get('Utterance', ''), r.get('Emotion', ''), sentiment=r.get('Sentiment', ''))
                    row['details'] = {k: r.get(k, '') for k in ('Season', 'Episode', 'StartTime', 'EndTime')}
                    row['_clip'] = f'dia{did}_utt{uid}.mp4'
                    rows.append(row)
    elif source_id == 'emorynlp':
        mapping = {'trn': 'train', 'dev': 'dev', 'tst': 'test'}
        for path in files:
            split = mapping.get(path.stem.split('-')[-1], path.stem.split('-')[-1])
            data = json.loads(path.read_text(encoding='utf-8-sig'))
            for episode in data.get('episodes', []):
                for scene in episode.get('scenes', []):
                    for r in scene.get('utterances', []):
                        row = _row(r['utterance_id'], split, scene['scene_id'], ', '.join(r.get('speakers', [])),
                                   r.get('transcript', ''), r.get('emotion', ''))
                        row['details'] = {'剧集': episode.get('episode_id', ''), '场景': scene['scene_id']}
                        rows.append(row)
    elif source_id == 'iemocap':
        pattern = re.compile(r'^\[([\d.]+)\s*-\s*([\d.]+)\]\s+(\S+)\s+(\S+)\s+\[([^]]+)\]')
        transcripts = {}
        for p in files:
            if p.parent.name == 'transcriptions':
                for line in p.read_text(encoding='utf-8', errors='replace').splitlines():
                    match = re.match(r'^(\S+)\s+\[[^]]+\]:\s*(.*)', line)
                    if match:
                        transcripts[match[1]] = match[2]
        for p in files:
            if p.parent.name != 'EmoEvaluation':
                continue
            session = p.parents[2].name
            for line in p.read_text(encoding='utf-8', errors='replace').splitlines():
                match = pattern.match(line)
                if not match:
                    continue
                start, end, identifier, label, vad = match.groups()
                row = _row(identifier, session, p.stem, identifier.rsplit('_', 1)[-1][0],
                           transcripts.get(identifier, ''), label, start=float(start), end=float(end))
                row['details'] = {'对话类型': '即兴' if 'impro' in p.stem else '剧本', 'V / A / D': vad,
                                  '开始（秒）': float(start), '结束（秒）': float(end)}
                rows.append(row)
    elif source_id == 'seed-iv':
        for path in files:
            relative = path.relative_to(root)
            kind, session = relative.parts[:2]
            row = _row(_key(relative.as_posix()), session, kind, f'S{path.stem.split("_")[0]}', path.name)
            row['details'] = {'数据类型': SEED_KINDS[kind], '文件大小': path.stat().st_size}
            rows.append(row)
    else:
        for path in files:
            relative = path.relative_to(root)
            partition = relative.parts[0] if len(relative.parts) > 1 else '未分组'
            row = _row(_key(relative.as_posix()), partition, relative.parent.as_posix(), text=path.name)
            row['details'] = {'文件': relative.as_posix(), '字节数': path.stat().st_size, '格式': path.suffix[1:]}
            rows.append(row)
    if source_id == 'iemocap':
        rows.sort(key=lambda r: (r['partition'], r['group'], r['start'], r['id']))
    elif source_id in {'meld', 'emorynlp'}:
        order = {'train': 0, 'dev': 1, 'test': 2}
        rows.sort(key=lambda r: order.get(r['partition'], 3))
    return tuple(rows)


def _decorate(source_id, root, original):
    row = {k: v for k, v in original.items() if not k.startswith('_')}
    assets = []
    if source_id == 'meld':
        folder = {'train': 'train_splits', 'dev': 'dev_splits_complete', 'test': 'output_repeated_splits_test'}[row['partition']]
        assets.append(_asset(root, root / folder / original['_clip'], '视频（含音轨）'))
    elif source_id == 'iemocap':
        session = root / 'IEMOCAP_full_release' / row['partition']
        assets.append(_asset(root, session / 'sentences/wav' / row['group'] / f"{row['id']}.wav", '语音片段'))
        assets.append(_asset(root, session / 'dialog/avi/DivX' / f"{row['group']}.avi", '对话视频'))
        mocap = session / 'sentences/MOCAP_rotated' / row['group'] / f"{row['id']}.txt"
        assets.append(_asset(root, mocap, '动作捕捉数值'))
    elif source_id == 'noxi':
        path = file_for(source_id, row['id'], MEDIA | TEXT)
        assets.append(_asset(root, path, '文件预览'))
    row['assets'] = [a for a in assets if a]
    if source_id == 'meld' and not row['assets']:
        row['media_note'] = '未找到对应视频'
    return row


def browse(source_id, partition='', group='', emotion='', query='', offset=0, limit=30):
    item = source(source_id)
    root = root_for(source_id)
    rows = _index(source_id, str(root), _signature(source_id, root))
    partition_counts = Counter(r['partition'] for r in rows)
    in_partition = [r for r in rows if not partition or r['partition'] == partition]
    groups = Counter(r['group'] for r in in_partition)
    labels = Counter(r['emotion'] for r in in_partition if r['emotion'])
    needle = query.strip().casefold()
    filtered = [r for r in in_partition if (not group or r['group'] == group) and (not emotion or r['emotion'] == emotion)
                and (not needle or needle in ' '.join(str(r.get(k, '')) for k in ('id', 'speaker', 'text', 'group', 'sentiment', '_clip')).casefold())]
    notes = []
    if source_id == 'emorynlp':
        notes.append('此版本只含文本和情绪标签，没有对应音视频。')
    if source_id == 'iemocap':
        notes.append('V / A / D 为原始愉悦度、唤醒度、支配度评分；保留全部原始情绪标签，不合并类别。AVI 若无法播放，可试听 WAV 片段。')
    if not rows:
        notes.append('尚未发现可浏览的解压数据。' + ('请取得授权后导入 NoXi 数据。' if source_id == 'noxi' else '请检查数据是否已解压到配置目录。'))
    return {'source': {'id': source_id, 'name': item['name'], 'description': DESCRIPTIONS[source_id]},
            'summary': {'samples': len(rows), 'groups': len({(r['partition'], r['group']) for r in rows}), 'partitions': len(partition_counts)},
            'partitions': [{'id': k, 'count': v} for k, v in partition_counts.items()],
            'groups': [{'id': k, 'count': v} for k, v in sorted(groups.items())],
            'emotions': [{'id': k, 'count': v} for k, v in sorted(labels.items())],
            'rows': [_decorate(source_id, root, r) for r in filtered[offset:offset + limit]],
            'total': len(filtered), 'offset': offset, 'limit': limit, 'notes': notes}


@lru_cache(maxsize=16)
def _mat_variables(path_text, mtime, size):
    from scipy.io import whosmat
    return [{'name': name, 'shape': list(shape), 'dtype': dtype} for name, shape, dtype in whosmat(path_text)]


def mat_preview(token, variable='', channel=0, band=0):
    import numpy as np
    from scipy.io import loadmat
    from eeg_emostudio.data.seed_iv import SESSION_LABELS, CLASS_NAMES_ZH, CHANNELS, BANDS
    path = file_for('seed-iv', token, {'.mat'})
    if path.relative_to(root_for('seed-iv')).parts[0] not in SEED_KINDS:
        raise FileNotFoundError('不支持的 MAT 文件')
    info = path.stat()
    variables = _mat_variables(str(path), info.st_mtime_ns, info.st_size)
    result = {'filename': path.name, 'variables': variables, 'preview': None}
    if not variable:
        return result
    metadata = next((v for v in variables if v['name'] == variable), None)
    if metadata is None:
        raise FileNotFoundError('变量不存在')
    if math.prod(metadata['shape']) > 32_000_000 or metadata['dtype'] not in {'double', 'single', 'int16', 'int32', 'uint16', 'uint8', 'int8', 'uint32', 'int64', 'uint64', 'logical'}:
        raise ValueError('该变量过大或不是可预览的实数数组，请查看变量形状')
    with _MAT_READ_SLOTS:
        array = np.asarray(loadmat(path, variable_names=[variable])[variable])
    if np.iscomplexobj(array) or array.ndim not in (1, 2, 3) or not array.size:
        raise ValueError('该变量不支持曲线预览')
    channels = array.shape[0] if array.ndim > 1 else 1
    bands = array.shape[2] if array.ndim == 3 else 1
    if channel >= channels or band >= bands:
        raise ValueError('通道或频带索引超出范围')
    series = array if array.ndim == 1 else array[channel] if array.ndim == 2 else array[channel, :, band]
    x = np.unique(np.linspace(0, len(series) - 1, min(800, len(series)), dtype=int))
    values = [float(series[i]) if np.isfinite(series[i]) else None for i in x]
    preview = {'x': x.tolist(), 'y': values, 'channels': channels, 'bands': bands,
               'shape': list(array.shape), 'points': len(series), 'channel': channel, 'band': band,
               'channel_names': CHANNELS if channels == 62 and path.relative_to(root_for('seed-iv')).parts[0].startswith('eeg_') else [str(i) for i in range(channels)],
               'band_names': BANDS if bands == 5 and array.ndim == 3 else [str(i) for i in range(bands)],
               'note': '按索引等间隔抽样展示数值，不代表重采样或预处理后的信号。'}
    match = re.search(r'(\d+)$', variable)
    session = path.parent.name
    if match and session.isdigit():
        trial = int(match[1])
        labels = SESSION_LABELS.get(int(session), [])
        if 1 <= trial <= len(labels):
            preview['trial'] = trial
            preview['emotion'] = CLASS_NAMES_ZH[labels[trial - 1]]
    result['preview'] = preview
    return result


def text_preview(source_id, token):
    path = file_for(source_id, token, TEXT)
    with path.open('rb') as handle:
        data = handle.read(16385)
    return {'name': path.name, 'text': data[:16384].decode('utf-8-sig', errors='replace'),
            'truncated': len(data) > 16384}
