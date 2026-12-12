"""synth_traces.py — deterministic synthetic benchmark generator.

Two distinct interaction styles, each rendered as enrolled_normal, enrolled_fatigued,
stranger, habit_mimic. Deterministic (seeded per profile, no global RNG state).
"""
from __future__ import annotations

import random

DIRECT_KEY, VIRTUAL_GRID, BATCH_INSERT = "DIRECT_KEY", "VIRTUAL_GRID", "BATCH_INSERT"


def _trajectory(rng, style, n, fatigued=False):
    ticks = []
    ts = 0
    x = rng.random()
    y = rng.random()
    base_dt = 16 if style == "mouse" else 120  # ms base cadence
    if fatigued:
        base_dt = int(base_dt * 1.6)
    for _ in range(n):
        dt = max(1, int(rng.gauss(base_dt, base_dt * 0.3)))
        ts += dt
        step = 0.02 if style == "mouse" else 0.08
        if fatigued:
            step *= 0.6
        x = min(1.0, max(0.0, x + rng.uniform(-step, step)))
        y = min(1.0, max(0.0, y + rng.uniform(-step, step)))
        kind = "click" if rng.random() < (0.15 if style == "mouse" else 0.30) else "move"
        ticks.append((ts, round(x, 4), round(y, 4), kind))
    return ticks


def _bursts(rng, style, fatigued=False):
    bursts = []
    if style == "mouse":
        # fast trajectory + DIRECT_KEY keystrokes
        for _ in range(rng.randint(3, 6)):
            bursts.append((DIRECT_KEY, rng.randint(1, 3), rng.randint(80, 200)))
    else:
        # slow trajectory + batch-inserted text bursts, some virtual grid
        for _ in range(rng.randint(2, 4)):
            bursts.append((BATCH_INSERT, rng.randint(4, 12), rng.randint(20, 80)))
        for _ in range(rng.randint(0, 2)):
            bursts.append((VIRTUAL_GRID, rng.randint(1, 2), rng.randint(150, 300)))
    if fatigued:
        bursts = [(c, max(1, n - 1), int(d * 1.5)) for (c, n, d) in bursts]
    return bursts


def make_session(seed, style, profile_id, fatigued=False, stranger=False, mimic_of=None):
    rng = random.Random(hash((seed, style, profile_id, fatigued, stranger, mimic_of)) & 0x7fffffff)
    if stranger:
        # a different underlying rhythm: opposite style dynamics
        other = "keys" if style == "mouse" else "mouse"
        t = _trajectory(rng, other, rng.randint(40, 80), fatigued)
        b = _bursts(rng, other, fatigued)
    elif mimic_of is not None:
        # habit mimic: copy profile_id's style shape but with small noise offset
        rng2 = random.Random(hash((seed, style, mimic_of, fatigued)) & 0x7fffffff)
        t = _trajectory(rng2, style, rng.randint(40, 80), fatigued)
        # perturb
        t = [(ts, round(min(1, max(0, x + rng.uniform(-0.03, 0.03))), 4),
              round(min(1, max(0, y + rng.uniform(-0.03, 0.03))), 4), k) for (ts, x, y, k) in t]
        b = _bursts(rng2, style, fatigued)
    else:
        t = _trajectory(rng, style, rng.randint(40, 80), fatigued)
        b = _bursts(rng, style, fatigued)
    return (t, b)


def build_benchmark(seed=1, profiles=4):
    """Return dict profile_id -> {enrolled_normal, enrolled_fatigued, stranger, habit_mimic}
    plus the list of styles used. Two distinct interaction styles are always produced."""
    styles = ["mouse", "keys"]
    bench = {}
    for pid in range(profiles):
        style = styles[pid % len(styles)]
        bench[pid] = {
            "style": style,
            "enrolled_normal": [make_session(seed, style, pid) for _ in range(6)],
            "enrolled_fatigued": [make_session(seed, style, pid, fatigued=True) for _ in range(4)],
            "stranger": [make_session(seed, style, pid + 100, stranger=True) for _ in range(6)],
            "habit_mimic": [make_session(seed, style, pid + 200, mimic_of=pid) for _ in range(6)],
        }
    return bench
