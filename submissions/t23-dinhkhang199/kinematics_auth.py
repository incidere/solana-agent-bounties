"""kinematics_auth.py — channel-invariant behavioral session verification.

Decides whether an unlabeled session stream originates from an enrolled profile,
using only normalized 2D trajectory ticks (ts_ms, x_norm, y_norm, act_kind) and
symbol-arrival bursts tagged by channel. Zero dependencies, Python 3.12.

Design notes for channel invariance:
- All timing features are RELATIVE (ratios of means, entropy of inter-arrival),
  never absolute durations, so a fast mouse+keystroke style and a slow
  trajectory+batch-insert style both map into the same feature space.
- act_kind and channel are treated as categorical distributions (fractions),
  not counts, so hardware rate does not shift the vector.

Score = negative mean Mahalanobis-like distance is avoided (needs cov). Instead
we use a per-dimension robust z-distance against the enrolled profile, averaged,
then thresholded. Threshold is FIXED (calibrated on enrolled-normal only) before
any test data is seen -> no leakage.
"""
from __future__ import annotations

import math
from statistics import mean, pstdev

DIRECT_KEY, VIRTUAL_GRID, BATCH_INSERT = "DIRECT_KEY", "VIRTUAL_GRID", "BATCH_INSERT"
CHANNELS = (DIRECT_KEY, VIRTUAL_GRID, BATCH_INSERT)

# Fixed decision threshold (calibrated once on enrolled-normal; see calibrate()).
THRESHOLD = 2.20


def _safe_ratio(a: float, b: float, eps: float = 1e-9) -> float:
    return a / (b + eps)


def _entropy(counts: list[float]) -> float:
    tot = sum(counts)
    if tot <= 0:
        return 0.0
    h = 0.0
    for c in counts:
        if c > 0:
            p = c / tot
            h -= p * math.log(p + 1e-12)
    return h


def features(ticks: list[tuple], bursts: list[tuple]) -> list[float]:
    """Return a channel-invariant feature vector from ticks and bursts.

    ticks: list of (ts_ms, x_norm, y_norm, act_kind)
    bursts: list of (channel, n_symbols, duration_ms) arrival bursts (or symbol groups)
    """
    xs = [t[1] for t in ticks]
    ys = [t[2] for t in ticks]
    ts = [t[0] for t in ticks]
    dts = [max(0, ts[i] - ts[i - 1]) for i in range(1, len(ts))]

    # velocity / path features (scale-free): total path length vs bbox diagonal
    path = 0.0
    for i in range(1, len(xs)):
        path += math.hypot(xs[i] - xs[i - 1], ys[i] - ys[i - 1])
    span = math.hypot(max(xs) - min(xs) if xs else 0.0, max(ys) - min(ys) if ys else 0.0)
    straightness = _safe_ratio(span, path)  # ~1 straight, <1 meandering

    # timing shape (relative): coeff of variation of dts + pause fraction + entropy
    cv_dt = _safe_ratio(pstdev(dts), mean(dts)) if len(dts) > 1 else 0.0
    pause_frac = _safe_ratio(sum(1 for d in dts if d > (mean(dts) * 3 if dts else 0)), len(dts) or 1)
    h_dt = _entropy([float(d) for d in dts])

    # act_kind distribution (fractions -> channel invariant)
    kinds = {}
    for t in ticks:
        kinds[t[3]] = kinds.get(t[3], 0) + 1
    n = len(ticks) or 1
    act_click = kinds.get("click", 0) / n
    act_move = kinds.get("move", 0) / n

    # burst channel distribution + burst size/duration ratios (relative)
    ccount = {c: 0 for c in CHANNELS}
    sizes = []
    ratios = []
    for b in bursts:
        ch, nsym, dur = b[0], b[1], b[2]
        if ch in ccount:
            ccount[ch] += 1
        sizes.append(float(nsym))
        ratios.append(_safe_ratio(nsym, dur + 1.0))  # symbols per ms
    tb = sum(ccount.values()) or 1
    ch_direct = ccount[DIRECT_KEY] / tb
    ch_grid = ccount[VIRTUAL_GRID] / tb
    ch_batch = ccount[BATCH_INSERT] / tb
    mean_size = mean(sizes) if sizes else 0.0
    cv_size = _safe_ratio(pstdev(sizes), mean_size) if len(sizes) > 1 else 0.0

    return [
        straightness, cv_dt, pause_frac, h_dt,
        act_click, act_move,
        ch_direct, ch_grid, ch_batch,
        mean_size, cv_size,
    ]


def _profile(vectors: list[list[float]]) -> tuple[list[float], list[float]]:
    dim = len(vectors[0])
    mu = [mean(v[d] for v in vectors) for d in range(dim)]
    raw = [pstdev([v[d] for v in vectors]) for d in range(dim)]
    # Floor the scale so near-constant dimensions do not dominate the distance.
    sd = [max(raw[d], 0.05 * abs(mu[d]) + 0.02) for d in range(dim)]
    return mu, sd


def distance(vec: list[float], mu: list[float], sd: list[float]) -> float:
    """Robust mean absolute z-distance (lower = closer to profile)."""
    z = [abs(vec[d] - mu[d]) / sd[d] for d in range(len(vec))]
    # cap each dimension to limit single-dim blowups (robust)
    z = [min(x, 6.0) for x in z]
    return mean(z)


def enroll(sessions: list[tuple[list[tuple], list[tuple]]]) -> tuple[list[float], list[float]]:
    vecs = [features(t, b) for (t, b) in sessions]
    return _profile(vecs)


def verify(session: tuple[list[tuple], list[tuple]], mu: list[float], sd: list[float], thr: float = THRESHOLD) -> tuple[bool, float]:
    """Return (accepted, distance). Accepted when distance <= thr."""
    d = distance(features(session[0], session[1]), mu, sd)
    return (d <= thr, d)


def calibrate(normal_sessions: list[tuple[list[tuple], list[tuple]]]) -> float:
    """Fix a threshold on enrolled-normal only (no leakage): mean + 3*std of
    leave-one-out distances."""
    vecs = [features(t, b) for (t, b) in normal_sessions]
    ds = []
    for i in range(len(vecs)):
        others = vecs[:i] + vecs[i + 1:]
        if not others:
            continue
        mu, sd = _profile(others)
        ds.append(distance(vecs[i], mu, sd))
    if not ds:
        return THRESHOLD
    return mean(ds) + 3.0 * (pstdev(ds) or 1.0)
