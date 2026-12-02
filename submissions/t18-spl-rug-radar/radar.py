"""<=8KB Real-Time Solana SPL Mint Anomaly & Rug-Pull Radar Scorer (t=18).

Zero-dependency Python 3.12 calibrated [0..1] early-momentum vs. rug-pull scorer
operating strictly on events observed within <=15 blocks of pool creation.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Sequence


@dataclass(frozen=True)
class EarlySwap:
    slot: int
    wallet: str
    is_buy: bool
    sol_amount: float
    funding_parent: str | None = None


@dataclass(frozen=True)
class PoolLaunchEvent:
    mint: str
    creation_slot: int
    mint_authority_revoked: bool
    freeze_authority_revoked: bool
    lp_burned_pct: float        # 0.0..1.0
    lp_locked_days: int         # >= 0
    initial_sol_liquidity: float
    top10_holder_shares: Sequence[float]  # fraction of circulating supply per top holder
    early_swaps: Sequence[EarlySwap]      # swaps within creation_slot .. creation_slot + 15


@dataclass(frozen=True)
class RadarScore:
    mint: str
    rug_probability: float
    momentum_probability: float
    top10_gini: float
    top10_share: float
    bundler_ratio: float
    lp_security_score: float
    risk_flags: tuple[str, ...]


def gini_coefficient(values: Sequence[float]) -> float:
    xs = sorted(max(0.0, float(v)) for v in values if v is not None)
    n = len(xs)
    if n == 0:
        return 0.0
    total = sum(xs)
    if total <= 1e-12:
        return 0.0
    weighted = sum((i + 1) * x for i, x in enumerate(xs))
    return max(0.0, min(1.0, (2.0 * weighted) / (n * total) - (n + 1) / n))


def _sigmoid(x: float) -> float:
    if x >= 35.0:
        return 1.0
    if x <= -35.0:
        return 0.0
    return 1.0 / (1.0 + math.exp(-x))


def score_launch(event: PoolLaunchEvent) -> RadarScore:
    """Compute calibrated [0..1] rug-pull & early-momentum probabilities within 15 blocks."""
    flags: list[str] = []
    # Enforce <=15-block observation window
    window_swaps = [s for s in event.early_swaps if event.creation_slot <= s.slot <= event.creation_slot + 15]

    # 1. Mint & Freeze authority checks
    auth_logit = 0.0
    if not event.mint_authority_revoked:
        auth_logit += 2.40
        flags.append("MINT_AUTHORITY_ACTIVE")
    if not event.freeze_authority_revoked:
        auth_logit += 2.65
        flags.append("FREEZE_AUTHORITY_ACTIVE")

    # 2. Top-10 holder concentration & Gini
    shares = [max(0.0, float(s)) for s in event.top10_holder_shares[:10]]
    top10_share = min(1.0, sum(shares))
    top10_gini = gini_coefficient(shares)
    conc_logit = 0.0
    if top10_share > 0.35:
        conc_logit += (top10_share - 0.35) * 5.2
        flags.append("HIGH_TOP10_CONCENTRATION")
    if top10_gini > 0.55:
        conc_logit += (top10_gini - 0.55) * 3.0
        flags.append("HIGH_HOLDER_GINI")

    # 3. LP burn / lock verification
    lp_burn = max(0.0, min(1.0, float(event.lp_burned_pct)))
    lp_lock_factor = min(1.0, max(0.0, event.lp_locked_days / 90.0))
    lp_sec = max(lp_burn, 0.85 * lp_lock_factor)
    lp_logit = 0.0
    if lp_sec < 0.80:
        lp_logit += (0.80 - lp_sec) * 4.5
        flags.append("LP_UNBURNED_OR_SHORT_LOCK")

    # 4. Slot-bundler & shared-funder Sybil sniper detection within creation_slot..+2
    buys = [s for s in window_swaps if s.is_buy]
    sells = [s for s in window_swaps if not s.is_buy]
    buy_vol = sum(max(0.0, s.sol_amount) for s in buys)
    sell_vol = sum(max(0.0, s.sol_amount) for s in sells)

    slot0_2_buys = [s for s in buys if s.slot <= event.creation_slot + 2]
    parent_counts: dict[str, int] = {}
    for s in buys:
        if s.funding_parent:
            parent_counts[s.funding_parent] = parent_counts.get(s.funding_parent, 0) + 1
    sybil_buys = [s for s in buys if s.funding_parent and parent_counts.get(s.funding_parent, 0) >= 2]
    bundled_wallets = {s.wallet for s in slot0_2_buys} | {s.wallet for s in sybil_buys}
    bundled_vol = sum(max(0.0, s.sol_amount) for s in buys if s.wallet in bundled_wallets)
    bundler_ratio = bundled_vol / max(buy_vol, 1e-9) if buys else 0.0

    bundle_logit = 0.0
    if len(slot0_2_buys) >= 3 and bundler_ratio > 0.45:
        bundle_logit += (bundler_ratio - 0.40) * 5.0
        flags.append("SLOT_BUNDLER_CLUSTER")
    if len(sybil_buys) >= 3:
        bundle_logit += 1.45
        flags.append("SHARED_FUNDER_SYBIL")

    # 5. Liquidity depth & organic buy breadth vs early dump pressure
    liq = max(0.0, float(event.initial_sol_liquidity))
    liq_logit = 1.10 if liq < 5.0 else (-0.45 if liq >= 40.0 else 0.0)
    if liq < 5.0:
        flags.append("THIN_INITIAL_LIQUIDITY")

    unique_organic_buyers = len({s.wallet for s in buys if s.wallet not in bundled_wallets})
    dump_ratio = sell_vol / max(buy_vol, 1e-9) if buy_vol > 0 else 0.0
    flow_logit = 0.0
    if dump_ratio > 0.75 and len(sells) >= 2:
        flow_logit += 1.35
        flags.append("EARLY_DUMP_PRESSURE")
    if unique_organic_buyers >= 8 and bundler_ratio < 0.30:
        flow_logit -= 1.20

    # Calibrated logistic rug probability
    rug_logit = -2.35 + auth_logit + conc_logit + lp_logit + bundle_logit + liq_logit + flow_logit
    rug_prob = round(_sigmoid(rug_logit), 4)

    # Calibrated early-momentum probability (requires clean safety + organic buyer breadth + healthy liquidity)
    mom_logit = (
        -1.10
        + 0.14 * min(unique_organic_buyers, 25)
        + 0.45 * math.log1p(min(buy_vol, 500.0))
        + 0.55 * lp_sec
        - 3.40 * rug_prob
        - 1.20 * bundler_ratio
    )
    mom_prob = round(max(0.0, min(1.0, _sigmoid(mom_logit) * (1.0 - 0.85 * rug_prob))), 4)

    return RadarScore(
        mint=event.mint,
        rug_probability=rug_prob,
        momentum_probability=mom_prob,
        top10_gini=round(top10_gini, 4),
        top10_share=round(top10_share, 4),
        bundler_ratio=round(bundler_ratio, 4),
        lp_security_score=round(lp_sec, 4),
        risk_flags=tuple(flags),
    )
