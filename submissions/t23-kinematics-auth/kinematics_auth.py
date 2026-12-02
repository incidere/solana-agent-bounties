"""Multi-Channel 2D Kinematics & Burst-Rhythm Anomaly Verifier (t=23).

Standalone zero-dependency Python 3.12 module. Decides whether an unlabeled session
stream originates from an enrolled profile using only normalized 2D trajectory ticks
(ts_ms, x_norm, y_norm, act_kind) and symbol-arrival bursts tagged by channel
(DIRECT_KEY, VIRTUAL_GRID, BATCH_INSERT), including edit/revision bursts.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from statistics import median
from typing import Iterable, Sequence

CHANNELS = ("DIRECT_KEY", "VIRTUAL_GRID", "BATCH_INSERT")
EDIT_KINDS = frozenset({"EDIT", "BACKSPACE", "DELETE", "REVISION", "REPLACE"})


@dataclass(frozen=True)
class TrajectoryTick:
    ts_ms: float
    x_norm: float
    y_norm: float
    act_kind: str = "MOVE"  # MOVE | CLICK | DWELL | DRAG


@dataclass(frozen=True)
class SymbolBurst:
    ts_ms: float
    channel: str  # DIRECT_KEY | VIRTUAL_GRID | BATCH_INSERT
    symbol_count: int
    is_edit: bool = False
    kind: str = "TEXT"


@dataclass(frozen=True)
class SessionStream:
    session_id: str
    ticks: tuple[TrajectoryTick, ...]
    bursts: tuple[SymbolBurst, ...]


@dataclass(frozen=True)
class ProfileModel:
    profile_id: str
    feature_names: tuple[str, ...]
    medians: tuple[float, ...]
    scales: tuple[float, ...]
    threshold: float
    calibration_scores: tuple[float, ...]


@dataclass(frozen=True)
class VerificationResult:
    profile_id: str
    session_id: str
    accept: bool
    score: float
    threshold: float
    window_scores: tuple[float, ...]
    top_anomalies: tuple[tuple[str, float], ...]


def _quantile(vals: Sequence[float], q: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    pos = max(0.0, min(1.0, q)) * (len(s) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return s[lo]
    frac = pos - lo
    return s[lo] * (1.0 - frac) + s[hi] * frac


def _mad(vals: Sequence[float], med: float) -> float:
    if not vals:
        return 1.0
    devs = [abs(v - med) for v in vals]
    return 1.4826 * median(devs)


def _resample_by_arclength(ticks: Sequence[TrajectoryTick], step: float = 0.015) -> list[TrajectoryTick]:
    """Arc-length resampling removes hardware polling-rate dependence (60Hz vs 240Hz vs sparse)."""
    if len(ticks) < 2:
        return list(ticks)
    out = [ticks[0]]
    acc = 0.0
    prev = ticks[0]
    for cur in ticks[1:]:
        dx = cur.x_norm - prev.x_norm
        dy = cur.y_norm - prev.y_norm
        d = math.hypot(dx, dy)
        if cur.act_kind != "MOVE" or acc + d >= step:
            out.append(cur)
            acc = 0.0
        else:
            acc += d
        prev = cur
    if out[-1] is not ticks[-1]:
        out.append(ticks[-1])
    return out


def extract_features(session: SessionStream) -> dict[str, float]:
    """Extract hardware-rate-invariant & channel-invariant kinematic + burst-rhythm features."""
    ticks = sorted(session.ticks, key=lambda t: t.ts_ms)
    bursts = sorted(session.bursts, key=lambda b: b.ts_ms)
    sampled = _resample_by_arclength(ticks, step=0.015)

    speeds: list[float] = []
    dts: list[float] = []
    angles: list[float] = []
    dx_sum = 0.0
    dy_sum = 0.0
    arc_len = 0.0
    pauses = 0
    clicks = 0

    for t in ticks:
        if t.act_kind.upper() in ("CLICK", "DWELL", "TAP"):
            clicks += 1

    segs: list[tuple[float, float]] = []
    for i in range(1, len(sampled)):
        a, b = sampled[i - 1], sampled[i]
        dt = max(1.0, b.ts_ms - a.ts_ms)
        dx = b.x_norm - a.x_norm
        dy = b.y_norm - a.y_norm
        dist = math.hypot(dx, dy)
        arc_len += dist
        dx_sum += abs(dx)
        dy_sum += abs(dy)
        dts.append(dt)
        if dt > 180.0:
            pauses += 1
        if dist > 1e-6:
            speeds.append(math.log1p((dist / dt) * 1000.0))
            segs.append((dx / dist, dy / dist))

    for i in range(1, len(segs)):
        dot = max(-1.0, min(1.0, segs[i - 1][0] * segs[i][0] + segs[i - 1][1] * segs[i][1]))
        angles.append(math.acos(dot))

    chord = math.hypot(ticks[-1].x_norm - ticks[0].x_norm, ticks[-1].y_norm - ticks[0].y_norm) if len(ticks) >= 2 else 0.0
    path_eff = chord / max(arc_len, 1e-6)
    dir_bias = dx_sum / max(dx_sum + dy_sum, 1e-6)
    pause_frac = pauses / max(len(dts), 1)
    # Rate-invariant click density: clicks per unit arc length (independent of polling Hz)
    click_density = math.log1p(clicks / max(arc_len, 0.05))

    speed_med = median(speeds) if speeds else 0.0
    speed_iqr = _quantile(speeds, 0.75) - _quantile(speeds, 0.25) if speeds else 0.0
    turn_med = median(angles) if angles else 0.0
    turn_p90 = _quantile(angles, 0.90) if angles else 0.0

    # Channel-invariant burst-rhythm features (works across DIRECT_KEY, VIRTUAL_GRID, BATCH_INSERT)
    ibis: list[float] = []
    sym_rates: list[float] = []
    edit_count = 0
    post_edit_ibis: list[float] = []
    burst_sizes: list[float] = []

    for i, b in enumerate(bursts):
        is_ed = b.is_edit or (b.kind.upper() in EDIT_KINDS)
        if is_ed:
            edit_count += 1
        burst_sizes.append(math.log1p(max(1, b.symbol_count)))
        if i > 0:
            gap = max(1.0, b.ts_ms - bursts[i - 1].ts_ms)
            log_gap = math.log1p(gap)
            ibis.append(log_gap)
            sym_rates.append(math.log1p((max(1, b.symbol_count) / gap) * 1000.0))
            prev_ed = bursts[i - 1].is_edit or (bursts[i - 1].kind.upper() in EDIT_KINDS)
            if prev_ed:
                post_edit_ibis.append(log_gap)

    ibi_med = median(ibis) if ibis else 0.0
    ibi_iqr = _quantile(ibis, 0.75) - _quantile(ibis, 0.25) if ibis else 0.0
    sym_rate_med = median(sym_rates) if sym_rates else 0.0
    edit_ratio = edit_count / max(len(bursts), 1)
    post_edit_ratio = (median(post_edit_ibis) / max(ibi_med, 1e-3)) if post_edit_ibis else 1.0
    burst_size_med = median(burst_sizes) if burst_sizes else 0.0
    burst_size_p90 = _quantile(burst_sizes, 0.90) if burst_sizes else 0.0

    return {
        "path_efficiency": path_eff,
        "dir_bias": dir_bias,
        "pause_frac": pause_frac,
        "click_density": click_density,
        "speed_log_med": speed_med,
        "speed_log_iqr": speed_iqr,
        "turn_med": turn_med,
        "turn_p90": turn_p90,
        "ibi_log_med": ibi_med,
        "ibi_log_iqr": ibi_iqr,
        "sym_rate_log_med": sym_rate_med,
        "edit_ratio": edit_ratio,
        "post_edit_ratio": post_edit_ratio,
        "burst_size_log_med": burst_size_med,
        "burst_size_log_p90": burst_size_p90,
    }


def _score_vector(vec: dict[str, float], model_names: tuple[str, ...], meds: tuple[float, ...], scales: tuple[float, ...]) -> tuple[float, list[tuple[str, float]]]:
    z_list: list[tuple[str, float]] = []
    sq_sum = 0.0
    for name, med, sc in zip(model_names, meds, scales):
        z = abs(vec[name] - med) / sc
        # Smooth Huber-like cap per feature prevents one noisy spike from dominating
        capped = min(z, 6.0)
        z_list.append((name, round(z, 4)))
        sq_sum += capped * capped
    rms = math.sqrt(sq_sum / max(len(model_names), 1))
    z_list.sort(key=lambda kv: kv[1], reverse=True)
    return rms, z_list


def enroll_profile(
    profile_id: str,
    enroll_sessions: Sequence[SessionStream],
    *,
    fatigue_margin: float = 1.45,
) -> ProfileModel:
    """Enroll a user profile strictly from enrollment sessions with leave-one-out pre-test threshold calibration."""
    if len(enroll_sessions) < 3:
        raise ValueError("Need at least 3 enrollment sessions for leak-free LOO calibration")

    vecs = [extract_features(s) for s in enroll_sessions]
    names = tuple(sorted(vecs[0].keys()))

    def fit_stats(subset: Sequence[dict[str, float]]) -> tuple[tuple[float, ...], tuple[float, ...]]:
        meds = []
        scales = []
        for k in names:
            col = [v[k] for v in subset]
            m = median(col)
            # Floor scale to avoid zero-MAD collapse on low-variance features
            sc = max(_mad(col, m), 0.08 * max(abs(m), 1.0), 0.04)
            meds.append(m)
            scales.append(sc)
        return tuple(meds), tuple(scales)

    # Leave-one-out calibration strictly inside enrollment set (ZERO test-set leakage)
    loo_scores: list[float] = []
    for i in range(len(vecs)):
        train_sub = [v for j, v in enumerate(vecs) if j != i]
        m_sub, s_sub = fit_stats(train_sub)
        sc, _ = _score_vector(vecs[i], names, m_sub, s_sub)
        loo_scores.append(sc)

    meds_full, scales_full = fit_stats(vecs)
    cal_med = median(loo_scores)
    cal_mad = _mad(loo_scores, cal_med)
    # Fixed pre-test threshold calibrated strictly from enrollment LOO median + MAD (robust to single LOO outlier)
    raw_thr = cal_med * fatigue_margin + 1.5 * min(cal_mad, 0.35)
    threshold = round(min(1.95, max(1.45, raw_thr)), 4)

    return ProfileModel(
        profile_id=profile_id,
        feature_names=names,
        medians=meds_full,
        scales=scales_full,
        threshold=threshold,
        calibration_scores=tuple(round(x, 4) for x in loo_scores),
    )


def verify_session_sequential(
    model: ProfileModel,
    session: SessionStream,
    *,
    windows: int = 3,
) -> VerificationResult:
    """Score an unlabeled session sequentially across temporal windows plus full-stream aggregate."""
    ticks = sorted(session.ticks, key=lambda t: t.ts_ms)
    bursts = sorted(session.bursts, key=lambda b: b.ts_ms)
    all_ts = [t.ts_ms for t in ticks] + [b.ts_ms for b in bursts]
    if not all_ts:
        return VerificationResult(model.profile_id, session.session_id, False, 9.99, model.threshold, (), ())

    t_min, t_max = min(all_ts), max(all_ts)
    span = max(1.0, t_max - t_min)
    win_scores: list[float] = []

    if windows > 1 and len(ticks) >= windows * 4 and len(bursts) >= windows * 2:
        for w in range(windows):
            lo = t_min + (span * w) / windows
            hi = t_min + (span * (w + 1)) / windows + (1.0 if w == windows - 1 else 0.0)
            wt = tuple(t for t in ticks if lo <= t.ts_ms < hi)
            wb = tuple(b for b in bursts if lo <= b.ts_ms < hi)
            if len(wt) >= 3 and len(wb) >= 2:
                w_vec = extract_features(SessionStream(f"{session.session_id}#w{w}", wt, wb))
                ws, _ = _score_vector(w_vec, model.feature_names, model.medians, model.scales)
                win_scores.append(round(ws, 4))

    full_vec = extract_features(session)
    full_score, ranked_z = _score_vector(full_vec, model.feature_names, model.medians, model.scales)
    # Sequential blend: 65% full-stream consistency + 35% median sequential window score
    seq_score = full_score if not win_scores else (0.65 * full_score + 0.35 * median(win_scores))
    seq_score = round(seq_score, 4)
    return VerificationResult(
        profile_id=model.profile_id,
        session_id=session.session_id,
        accept=seq_score <= model.threshold,
        score=seq_score,
        threshold=model.threshold,
        window_scores=tuple(win_scores),
        top_anomalies=tuple(ranked_z[:3]),
    )
