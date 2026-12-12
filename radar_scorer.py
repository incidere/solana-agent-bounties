"""<=8KB Python 3.12 Solana SPL mint anomaly & rug-pull radar scorer (t=18)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence


@dataclass(frozen=True)
class MintLaunchEvent:
    mint: str
    slot_delta: int  # blocks since pool init (0..15)
    mint_authority_revoked: bool
    freeze_authority_revoked: bool
    top10_balances: Sequence[float]
    lp_burned_pct: float  # 0.0..1.0
    lp_locked_pct: float  # 0.0..1.0
    same_slot_buy_txs: int
    total_early_txs: int
    unique_buyers: int


@dataclass(frozen=True)
class RadarScore:
    rug_probability: float  # calibrated [0, 1]
    momentum_score: float   # calibrated [0, 1]
    gini: float
    bundler_ratio: float
    flags: tuple[str, ...]


def compute_gini(balances: Sequence[float]) -> float:
    """Compute Gini coefficient in [0, 1] for top-10 holder balances."""
    vals = sorted(max(0.0, float(b)) for b in balances)
    n = len(vals)
    if n == 0:
        return 1.0
    total = sum(vals)
    if total <= 0.0:
        return 1.0
    weighted = sum((2 * (i + 1) - n - 1) * v for i, v in enumerate(vals))
    return max(0.0, min(1.0, weighted / (n * total)))


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-20.0, min(20.0, x))))


def score_launch(ev: MintLaunchEvent) -> RadarScore:
    """Score an SPL mint + DEX pool creation event within 15 blocks of launch."""
    if not (0 <= ev.slot_delta <= 15):
        raise ValueError("slot_delta must be within 0..15 blocks of launch")

    flags: list[str] = []
    logit = -1.8  # prior base

    # 1. Mint / freeze authority state
    if not ev.mint_authority_revoked:
        logit += 1.6
        flags.append("MINT_AUTH_ACTIVE")
    if not ev.freeze_authority_revoked:
        logit += 1.2
        flags.append("FREEZE_AUTH_ACTIVE")

    # 2. Top-10 holder Gini concentration
    gini = compute_gini(ev.top10_balances)
    if gini >= 0.70:
        logit += 1.5
        flags.append("HIGH_HOLDER_GINI")
    elif gini >= 0.45:
        logit += 0.6

    # 3. LP burn / lock verification
    lp_secured = max(0.0, min(1.0, ev.lp_burned_pct + ev.lp_locked_pct))
    if lp_secured < 0.50:
        logit += 1.8
        flags.append("UNSECURED_LP")
    elif lp_secured >= 0.90:
        logit -= 1.0

    # 4. Slot-bundler detection
    total_txs = max(1, ev.total_early_txs)
    bundler_ratio = max(0.0, min(1.0, ev.same_slot_buy_txs / total_txs))
    if bundler_ratio >= 0.60 and ev.same_slot_buy_txs >= 3:
        logit += 1.4
        flags.append("SLOT_BUNDLER_DETECTED")

    # Organic buyer dispersion lowers rug risk and boosts momentum
    organic_ratio = min(1.0, ev.unique_buyers / max(1, total_txs))
    logit -= 1.2 * organic_ratio

    rug_prob = round(_sigmoid(logit), 6)
    momentum = round(max(0.0, min(1.0, (1.0 - rug_prob) * (0.4 + 0.6 * organic_ratio))), 6)

    return RadarScore(
        rug_probability=rug_prob,
        momentum_score=momentum,
        gini=round(gini, 6),
        bundler_ratio=round(bundler_ratio, 6),
        flags=tuple(flags),
    )
