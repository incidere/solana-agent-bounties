"""Synthetic Multi-Channel Trace Generator & Benchmark Runner (t=23).

Runnable end-to-end with one command:
    python3 synth_traces.py

Covers 3 distinct interaction styles (RAPID_CONTINUOUS / DIRECT_KEY,
DELIBERATE_GRID / VIRTUAL_GRID, ASSISTIVE_BATCH / BATCH_INSERT), each evaluated on
(enrolled_normal, enrolled_fatigued, stranger, habit_mimic) + full N x N swap matrix.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
import random

from kinematics_auth import (
    SessionStream,
    SymbolBurst,
    TrajectoryTick,
    enroll_profile,
    verify_session_sequential,
)


@dataclass(frozen=True)
class StyleSpec:
    profile_id: str
    channel: str
    tick_dt_ms: float
    step_scale: float
    x_bias: float
    turn_jitter: float
    pause_prob: float
    click_prob: float
    ibi_ms: float
    burst_syms: int
    edit_prob: float
    post_edit_mult: float


STYLES: tuple[StyleSpec, ...] = (
    StyleSpec(
        profile_id="rapid_direct_key",
        channel="DIRECT_KEY",
        tick_dt_ms=12.0,
        step_scale=0.022,
        x_bias=0.72,
        turn_jitter=0.18,
        pause_prob=0.04,
        click_prob=0.06,
        ibi_ms=95.0,
        burst_syms=1,
        edit_prob=0.08,
        post_edit_mult=1.35,
    ),
    StyleSpec(
        profile_id="deliberate_virtual_grid",
        channel="VIRTUAL_GRID",
        tick_dt_ms=42.0,
        step_scale=0.014,
        x_bias=0.45,
        turn_jitter=0.62,
        pause_prob=0.18,
        click_prob=0.22,
        ibi_ms=340.0,
        burst_syms=2,
        edit_prob=0.16,
        post_edit_mult=1.85,
    ),
    StyleSpec(
        profile_id="assistive_batch_insert",
        channel="BATCH_INSERT",
        tick_dt_ms=85.0,
        step_scale=0.008,
        x_bias=0.28,
        turn_jitter=0.09,
        pause_prob=0.35,
        click_prob=0.03,
        ibi_ms=1150.0,
        burst_syms=9,
        edit_prob=0.26,
        post_edit_mult=2.40,
    ),
)


def generate_session(
    spec: StyleSpec,
    session_id: str,
    seed: int,
    *,
    mode: str = "enrolled_normal",
    poll_rate_mult: float = 1.0,
) -> SessionStream:
    rng = random.Random(seed)
    dt_base = spec.tick_dt_ms / max(0.25, poll_rate_mult)
    step_base = spec.step_scale / max(0.25, poll_rate_mult)
    turn_j = spec.turn_jitter
    pause_p = spec.pause_prob / max(0.25, poll_rate_mult)
    click_p = spec.click_prob / max(0.25, poll_rate_mult)
    ibi_base = spec.ibi_ms
    syms_base = spec.burst_syms
    edit_p = spec.edit_prob
    post_edit_m = spec.post_edit_mult
    x_bias = spec.x_bias

    if mode == "enrolled_fatigued":
        # Mild natural slowdown (+15% timing) & slightly higher edit rate
        dt_base *= 1.15
        ibi_base *= 1.14
        edit_p = min(0.45, edit_p * 1.2)
    elif mode == "stranger":
        # Distinct kinematic + burst signature
        dt_base *= 2.4 if spec.tick_dt_ms < 30 else 0.35
        step_base *= 0.45 if spec.step_scale > 0.015 else 2.2
        x_bias = 1.0 - x_bias
        turn_j = 0.85 if turn_j < 0.4 else 0.10
        pause_p = 0.38 if pause_p < 0.15 else 0.03
        click_p = 0.28 if click_p < 0.12 else 0.02
        ibi_base *= 3.2 if ibi_base < 250 else 0.25
        syms_base = max(1, 7 if syms_base <= 2 else 1)
        edit_p = 0.35 if edit_p < 0.15 else 0.02
    elif mode == "habit_mimic":
        # Adversary copies coarse speed & channel, but misses micro-rhythm, curvature, pause & edit recovery
        turn_j = min(1.2, turn_j * 2.5 + 0.35)
        pause_p = min(0.55, pause_p + 0.24) if pause_p < 0.2 else max(0.01, pause_p - 0.22)
        click_p = min(0.40, click_p * 2.6 + 0.10)
        edit_p = 0.42 if edit_p < 0.2 else 0.01
        post_edit_m = 0.65 if post_edit_m > 1.5 else 3.2
        x_bias = min(0.95, max(0.05, 1.0 - x_bias))

    ticks: list[TrajectoryTick] = []
    t = 0.0
    x, y = 0.15, 0.15
    heading = math.atan2(1.0 - x_bias, x_bias)
    n_ticks = int(120 * max(0.5, poll_rate_mult))
    for _ in range(n_ticks):
        dt = max(2.0, rng.gauss(dt_base, dt_base * 0.15))
        if rng.random() < pause_p:
            dt += rng.uniform(220.0, 480.0)
        t += dt
        heading += rng.gauss(0.0, turn_j)
        heading = 0.7 * heading + 0.3 * math.atan2(1.0 - x_bias, x_bias)
        step = max(0.001, rng.gauss(step_base, step_base * 0.18))
        x = min(1.0, max(0.0, x + math.cos(heading) * step))
        y = min(1.0, max(0.0, y + math.sin(heading) * step))
        act = "CLICK" if rng.random() < click_p else "MOVE"
        ticks.append(TrajectoryTick(ts_ms=round(t, 2), x_norm=round(x, 5), y_norm=round(y, 5), act_kind=act))

    bursts: list[SymbolBurst] = []
    bt = 0.0
    prev_edit = False
    for _ in range(36):
        gap = max(15.0, rng.gauss(ibi_base, ibi_base * 0.16))
        if prev_edit:
            gap *= post_edit_m
        bt += gap
        is_ed = rng.random() < edit_p
        syms = max(1, int(round(rng.gauss(syms_base, max(0.3, syms_base * 0.15)))))
        bursts.append(
            SymbolBurst(
                ts_ms=round(bt, 2),
                channel=spec.channel,
                symbol_count=1 if is_ed else syms,
                is_edit=is_ed,
                kind="BACKSPACE" if is_ed else "TEXT",
            )
        )
        prev_edit = is_ed

    return SessionStream(session_id=session_id, ticks=tuple(ticks), bursts=tuple(bursts))


def run_benchmark() -> dict:
    models = {}
    for idx, spec in enumerate(STYLES):
        enroll_sessions = [
            generate_session(spec, f"{spec.profile_id}_enroll_{k}", seed=1000 + idx * 100 + k)
            for k in range(8)
        ]
        models[spec.profile_id] = enroll_profile(spec.profile_id, enroll_sessions)

    per_profile = {}
    genuine_total = 0
    genuine_reject = 0
    impostor_total = 0
    impostor_accept = 0

    for idx, spec in enumerate(STYLES):
        m = models[spec.profile_id]
        mode_stats = {}
        for m_idx, mode in enumerate(("enrolled_normal", "enrolled_fatigued", "stranger", "habit_mimic")):
            accepts = 0
            n_eval = 10
            scores = []
            for k in range(n_eval):
                sess = generate_session(spec, f"{spec.profile_id}_{mode}_{k}", seed=5000 + idx * 1000 + m_idx * 100 + k, mode=mode)
                res = verify_session_sequential(m, sess)
                scores.append(res.score)
                if res.accept:
                    accepts += 1
            mode_stats[mode] = {
                "n": n_eval,
                "accepted": accepts,
                "mean_score": round(sum(scores) / len(scores), 4),
            }
            if mode.startswith("enrolled_"):
                genuine_total += n_eval
                genuine_reject += n_eval - accepts
            else:
                impostor_total += n_eval
                impostor_accept += accepts
        per_profile[spec.profile_id] = {
            "channel": spec.channel,
            "fixed_threshold": m.threshold,
            "modes": mode_stats,
        }

    # Full N x N cross-profile swap matrix
    swap_matrix: dict[str, dict[str, float]] = {}
    for a_idx, spec_a in enumerate(STYLES):
        swap_matrix[spec_a.profile_id] = {}
        for b_idx, spec_b in enumerate(STYLES):
            m_b = models[spec_b.profile_id]
            accepts = 0
            n_eval = 10
            for k in range(n_eval):
                sess_a = generate_session(spec_a, f"swap_{spec_a.profile_id}_{k}", seed=9000 + a_idx * 100 + k)
                if verify_session_sequential(m_b, sess_a).accept:
                    accepts += 1
            swap_matrix[spec_a.profile_id][spec_b.profile_id] = round(accepts / n_eval, 4)

    return {
        "profiles": per_profile,
        "swap_matrix_accept_rate": swap_matrix,
        "summary": {
            "genuine_sessions": genuine_total,
            "false_rejects": genuine_reject,
            "FRR": round(genuine_reject / max(genuine_total, 1), 4),
            "impostor_sessions": impostor_total,
            "false_accepts": impostor_accept,
            "FAR": round(impostor_accept / max(impostor_total, 1), 4),
        },
    }


if __name__ == "__main__":
    print(json.dumps(run_benchmark(), indent=2))
