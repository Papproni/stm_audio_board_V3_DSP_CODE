"""Capture repeated, independently seeded probes without changing pedal settings."""
import argparse
import hashlib
import tempfile
import threading
from pathlib import Path

import numpy as np

from .measurement import PRE_SECONDS, stimulus, unpack, write_json
from .profile_core import save_take

# Different seeds across partitions; identical PCM within each repeat group.
PLAN = (
    ('train', 'pink', 101), ('train', 'band_noise', 102),
    ('train', 'am_noise', 103), ('validation', 'band_noise', 201),
    ('test', 'pink', 301), ('test', 'am_noise', 302),
)
LEVELS = (-36., -24., -12., -6.1)


def repeat_error(first, second, rate, duration, lag):
    if lag < 0 or first.shape != second.shape or first.ndim != 1:
        raise ValueError('Invalid aligned repeat pair.')
    start = round(PRE_SECONDS*rate) + lag
    end = start + round(duration*rate)
    if end > len(first) or not np.isfinite(first).all() or not np.isfinite(second).all():
        raise ValueError('Invalid repeat length or nonfinite samples.')
    pre = round(.08*rate)
    a = first[start:end] - first[:pre].mean()
    b = second[start:end] - second[:pre].mean()
    energy = np.linalg.norm(a)
    if energy == 0:
        raise ValueError('Silent repeat reference.')
    return float(np.linalg.norm(a-b)/energy)


def capture_suite(board, out, stop, lag, notify=print, *, simulated=False):
    if board.rate != 96000 or not 0 <= lag <= board.rate//25:
        raise ValueError('Expected 96 kHz and a measured loopback lag.')
    duration, tail = .9, .4
    manifest = dict(sample_rate=board.rate, block_frames=board.block, loopback_lag=lag,
                    pre_seconds=PRE_SECONDS, sweep_seconds=duration, tail_seconds=tail,
                    channels=['OUT1 stimulus', 'IN2 capture'], simulated=simulated, takes=[], complete=False)
    for split, kind, seed in PLAN:
        for db in LEVELS:
            pcm = stimulus(kind, board.rate, board.block, db, duration, tail, seed=seed)
            digest = hashlib.sha256(pcm).hexdigest()
            first = None
            for rep in (1, 2):
                notify(f'{split} {kind} {db:g} dBFS, repeat {rep}/2')
                raw = board.capture(pcm, stop)
                name = f'{len(manifest["takes"])+1:03}.wav'
                peak = save_take(out/name, board.rate, pcm, raw)
                returned = unpack(raw)
                row = dict(file=name, split=split, excitation=kind, seed=seed,
                           drive_dbfs=db, repeat=rep, stimulus_sha256=digest, peak=peak)
                if peak < 1e-4 or peak >= .995:
                    row['valid'] = False
                    manifest['takes'].append(row)
                    write_json(out/'session.json', manifest)
                    raise RuntimeError('Silence or clipping: check the cables and pedal level.')
                row['valid'] = True
                if first is not None:
                    row['repeat_nrmse'] = repeat_error(first, returned, board.rate, duration, lag)
                first = returned
                manifest['takes'].append(row)
                write_json(out/'session.json', manifest)
    manifest['complete'] = True
    write_json(out/'session.json', manifest)
    return manifest

