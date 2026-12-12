"""Zero-dependency channel-invariant 2D kinematics & burst-rhythm auth verifier (t=23)."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

CHANNELS = ("DIRECT_KEY", "VIRTUAL_GRID", "BATCH_INSERT")


@dataclass(frozen=True)
class Tick:
    ts_ms: float
    x_norm: float
    y_norm: float
    act_kind: str  # e.g. "MOVE", "CLICK", "KEY", "EDIT"
    channel: str   # one of CHANNELS
    symbol_count: int = 1


def extract_features(ticks: Sequence[Tick]) -> list[float]:
    """Extract channel-invariant normalized kinematics & burst-rhythm features."""
    if len(ticks) < 3:
        return [0.0] * 6

    total_dt = max(1.0, ticks[-1].ts_ms - ticks[0].ts_ms)
    dists: list[float] = []
    dts: list[float] = []
    edit_count = 0
    burst_ratios: list[float] = []
    angles: list[float] = []

    for i in range(1, len(ticks)):
        dx = ticks[i].x_norm - ticks[i - 1].x_norm
        dy = ticks[i].y_norm - ticks[i - 1].y_norm
        dt = max(1.0, ticks[i].ts_ms - ticks[i - 1].ts_ms)
        d = math.hypot(dx, dy)
        dists.append(d)
        dts.append(dt)
        if d > 1e-6:
            angles.append(math.atan2(dy, dx))
        if ticks[i].act_kind == "EDIT":
            edit_count += 1
        if ticks[i].symbol_count > 1 or ticks[i].channel == "BATCH_INSERT":
            burst_ratios.append(ticks[i].symbol_count / dt)

    mean_dt = sum(dts) / len(dts)
    cv_dt = (math.sqrt(sum((t - mean_dt) ** 2 for t in dts) / len(dts)) / max(1.0, mean_dt))
    path_len = sum(dists)
    dx_total = ticks[-1].x_norm - ticks[0].x_norm
    dy_total = ticks[-1].y_norm - ticks[0].y_norm
    direct_dist = math.hypot(dx_total, dy_total)
    straightness = direct_dist / max(1e-6, path_len)
    heading_x = dx_total / max(1e-6, direct_dist)
    heading_y = dy_total / max(1e-6, direct_dist)
    edit_rate = edit_count / len(ticks)
    mean_burst = (sum(burst_ratios) / len(burst_ratios)) if burst_ratios else 0.0
    turn_rate = 0.0
    if len(angles) > 1:
        turn_rate = sum(abs(angles[i] - angles[i - 1]) for i in range(1, len(angles))) / len(angles)
    dt_scale = mean_dt / 100.0

    return [straightness, cv_dt, edit_rate, mean_burst * 10.0, turn_rate, dt_scale, heading_x, heading_y]


def _distance(a: Sequence[float], b: Sequence[float]) -> float:
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


class KinematicsAuthenticator:
    def __init__(self, threshold: float = 0.45):
        self.threshold = threshold
        self.profiles: dict[str, list[float]] = {}

    def enroll(self, profile_id: str, sessions: Sequence[Sequence[Tick]]) -> None:
        feats = [extract_features(s) for s in sessions]
        dim = len(feats[0])
        self.profiles[profile_id] = [sum(f[i] for f in feats) / len(feats) for i in range(dim)]

    def score(self, profile_id: str, session: Sequence[Tick]) -> float:
        centroid = self.profiles[profile_id]
        return _distance(centroid, extract_features(session))

    def verify(self, profile_id: str, session: Sequence[Tick]) -> bool:
        return self.score(profile_id, session) <= self.threshold
