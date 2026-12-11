"""kinematics_auth.py
Pure Python 3.12 Zero-Dependency Multi-Channel 2D Kinematics & Burst-Rhythm Anomaly Verifier.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple


class TraceTick:
    __slots__ = ("ts_ms", "x_norm", "y_norm", "act_kind")

    def __init__(self, ts_ms: int, x_norm: float, y_norm: float, act_kind: str) -> None:
        self.ts_ms = ts_ms
        self.x_norm = x_norm
        self.y_norm = y_norm
        self.act_kind = act_kind  # 'DIRECT_KEY', 'VIRTUAL_GRID', 'BATCH_INSERT'


class Profile:
    def __init__(
        self,
        name: str,
        feature_vector: List[float],
        feature_stds: List[float],
        thresholds: Dict[str, float],
    ) -> None:
        self.name = name
        self.feature_vector = feature_vector
        self.feature_stds = feature_stds
        self.thresholds = thresholds


def _mean(values: List[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _std(values: List[float], mean_val: Optional[float] = None) -> float:
    if len(values) <= 1:
        return 0.0
    m = mean_val if mean_val is not None else _mean(values)
    variance = sum((x - m) ** 2 for x in values) / (len(values) - 1)
    return math.sqrt(max(0.0, variance))


def _percentile(sorted_vals: List[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_vals[int(k)]
    return sorted_vals[int(f)] * (c - k) + sorted_vals[int(c)] * (k - f)


def _z_distance(fv: List[float], centroid: List[float], stds: List[float]) -> float:
    """Normalized RMS z-score distance across all feature dimensions."""
    sq_sum = 0.0
    for x, mu, sigma in zip(fv, centroid, stds):
        scale = max(sigma, 0.05)
        diff = (x - mu) / scale
        sq_sum += diff * diff
    return math.sqrt(sq_sum / max(len(fv), 1))


class KinematicsVerifier:
    """Channel-invariant 2D kinematics & burst-rhythm feature extractor and verifier."""

    @staticmethod
    def extract_features(ticks: List[TraceTick]) -> List[float]:
        if len(ticks) < 2:
            return [0.0] * 14

        sorted_ticks = sorted(ticks, key=lambda t: t.ts_ms)
        dt_list: List[float] = []
        vel_list: List[float] = []
        accel_list: List[float] = []
        jerk_list: List[float] = []
        channel_counts = {"DIRECT_KEY": 0, "VIRTUAL_GRID": 0, "BATCH_INSERT": 0}

        prev_tick = sorted_ticks[0]
        channel_counts[prev_tick.act_kind] = channel_counts.get(prev_tick.act_kind, 0) + 1
        prev_vel = 0.0
        prev_accel = 0.0

        for t in sorted_ticks[1:]:
            channel_counts[t.act_kind] = channel_counts.get(t.act_kind, 0) + 1
            dt = max(1.0, float(t.ts_ms - prev_tick.ts_ms))
            dt_list.append(dt)

            dx = t.x_norm - prev_tick.x_norm
            dy = t.y_norm - prev_tick.y_norm
            dist = math.sqrt(dx * dx + dy * dy)
            vel = dist / dt
            vel_list.append(vel)

            accel = (vel - prev_vel) / dt
            accel_list.append(accel)

            jerk = (accel - prev_accel) / dt
            jerk_list.append(jerk)

            prev_vel = vel
            prev_accel = accel
            prev_tick = t

        total_ticks = len(sorted_ticks)
        ch_direct = channel_counts["DIRECT_KEY"] / total_ticks
        ch_virtual = channel_counts["VIRTUAL_GRID"] / total_ticks
        ch_batch = channel_counts["BATCH_INSERT"] / total_ticks

        dt_mean = _mean(dt_list)
        dt_std = _std(dt_list, dt_mean)
        # Burst-rhythm indicators: coefficient of variation & lag-1 cadence ratio
        dt_cv = dt_std / max(dt_mean, 1.0)
        sorted_dt = sorted(dt_list)
        burst_ratio = _percentile(sorted_dt, 90.0) / max(_percentile(sorted_dt, 10.0), 1.0)

        vel_mean = _mean(vel_list)
        vel_std = _std(vel_list, vel_mean)
        accel_mean = _mean(accel_list)
        accel_std = _std(accel_list, accel_mean)
        jerk_mean = _mean(jerk_list)
        jerk_std = _std(jerk_list, jerk_mean)

        return [
            ch_direct,
            ch_virtual,
            ch_batch,
            dt_mean / 100.0,
            dt_std / 100.0,
            dt_cv,
            min(burst_ratio, 20.0) / 10.0,
            vel_mean * 1000.0,
            vel_std * 1000.0,
            accel_mean * 100000.0,
            accel_std * 100000.0,
            jerk_mean * 1000000.0,
            jerk_std * 1000000.0,
            float(total_ticks) / 100.0,
        ]

    @classmethod
    def calibrate_profile(
        cls, name: str, training_sessions: List[List[TraceTick]]
    ) -> Profile:
        if not training_sessions:
            raise ValueError("training_sessions must not be empty")
        feature_vectors = [cls.extract_features(s) for s in training_sessions]
        num_features = len(feature_vectors[0])

        centroid = [
            _mean([fv[i] for fv in feature_vectors]) for i in range(num_features)
        ]
        stds = [
            max(_std([fv[i] for fv in feature_vectors], centroid[i]), 0.08)
            for i in range(num_features)
        ]

        # Pre-test calibration strictly from enrolled training sessions (zero test-set leakage)
        train_dists = sorted(_z_distance(fv, centroid, stds) for fv in feature_vectors)
        p95 = _percentile(train_dists, 95.0)
        max_distance = max(2.2, p95 * 1.45)

        return Profile(
            name=name,
            feature_vector=centroid,
            feature_stds=stds,
            thresholds={"max_z_distance": max_distance},
        )

    @classmethod
    def verify_session(
        cls, profile: Profile, session_ticks: List[TraceTick]
    ) -> Tuple[bool, float]:
        session_fv = cls.extract_features(session_ticks)
        dist = _z_distance(session_fv, profile.feature_vector, profile.feature_stds)
        passed = dist <= profile.thresholds["max_z_distance"]
        similarity = 1.0 / (1.0 + dist)
        return passed, round(similarity, 4)
