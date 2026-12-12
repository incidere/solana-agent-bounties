#!/usr/bin/env python3
"""
Solana SPL Mint Anomaly & Rug-Pull Radar Scorer (Task t=18)
Size: < 8KB | Python 3.12 | Zero-Gas Heuristic Engine
"""
import asyncio
import math
import statistics
from typing import Any, Dict, List, Optional

WEIGHTS = {
    "mint_authority": 0.25,
    "freeze_authority": 0.20,
    "lp_lock": 0.25,
    "holder_gini": 0.15,
    "bundler_sniff": 0.15,
}


def calculate_gini(holdings: List[float]) -> float:
    """Compute Gini coefficient for top holder distribution [0..1]."""
    if not holdings or sum(holdings) == 0:
        return 1.0
    sorted_h = sorted(holdings)
    n = len(sorted_h)
    cum_sum = sum((i + 1) * val for i, val in enumerate(sorted_h))
    total = sum(sorted_h)
    if total == 0:
        return 1.0
    return (2 * cum_sum) / (n * total) - (n + 1) / n


def evaluate_slot_bundling(tx_signatures: List[Dict[str, Any]]) -> float:
    """Detect slot bundler patterns (Jito bundles / identical slot multi-tx)."""
    if not tx_signatures:
        return 0.5
    slots = [tx.get("slot", 0) for tx in tx_signatures]
    if not slots:
        return 0.0
    slot_counts = {s: slots.count(s) for s in set(slots)}
    max_dense = max(slot_counts.values()) if slot_counts else 1
    # Higher concentration of txns in single slot indicates bot bundling/sniping
    return min(1.0, max_dense / max(1, len(slots)))


class RugRadarScorer:

    def __init__(self, rpc_client: Any = None):
        self.rpc = rpc_client

    def score_mint(self, mint_info: Dict[str, Any]) -> Dict[str, Any]:
        """Ingest SPL mint + pool init metadata and output [0..1] rug risk score.

        mint_info schema:
          - mint_authority: str or None
          - freeze_authority: str or None
          - lp_burned_or_locked: bool
          - top_holders: list of float balances
          - recent_txs: list of dicts with 'slot'
          - block_age: int (blocks since launch, target <= 15)
        """
        # 1. Mint Authority Risk (Active mint authority = high rug vector)
        m_auth_score = (
            1.0
            if mint_info.get("mint_authority") is not None
            else 0.0
        )

        # 2. Freeze Authority Risk (Active freeze authority = instant lock risk)
        f_auth_score = (
            1.0
            if mint_info.get("freeze_authority") is not None
            else 0.0
        )

        # 3. LP Lock / Burn Verification
        lp_score = 0.0 if mint_info.get("lp_burned_or_locked", False) else 1.0

        # 4. Top-10 Holder Gini Concentration
        holders = mint_info.get("top_holders", [100.0])
        gini = calculate_gini(holders)
        gini_score = min(
            1.0, max(0.0, gini)
        )  # 1.0 = extreme whale concentration

        # 5. Slot Bundler / Sniffer Detection
        bundler_score = evaluate_slot_bundling(mint_info.get("recent_txs", []))

        # Weighted aggregate risk calculation
        raw_risk = (
            (m_auth_score * WEIGHTS["mint_authority"])
            + (f_auth_score * WEIGHTS["freeze_authority"])
            + (lp_score * WEIGHTS["lp_lock"])
            + (gini_score * WEIGHTS["holder_gini"])
            + (bundler_score * WEIGHTS["bundler_sniff"])
        )

        # Block age penalty modifier (>15 blocks reduces early anomaly certainty)
        block_age = mint_info.get("block_age", 1)
        age_multiplier = 1.0 if block_age <= 15 else max(0.7, 15 / block_age)
        calibrated_risk = round(min(1.0, max(0.0, raw_risk * age_multiplier)), 4)

        verdict = (
            "EXTREME_RUG"
            if calibrated_risk >= 0.75
            else (
                "HIGH_RISK"
                if calibrated_risk >= 0.45
                else "MODERATE_MOMENTUM" if calibrated_risk >= 0.2 else "SAFE"
            )
        )

        return {
            "calibrated_rug_probability": calibrated_risk,
            "verdict": verdict,
            "block_age": block_age,
            "metrics": {
                "mint_authority_active": m_auth_score > 0,
                "freeze_authority_active": f_auth_score > 0,
                "lp_secured": not mint_info.get(
                    "lp_burned_or_locked", False
                ),
                "gini_coefficient": round(gini, 3),
                "bundler_density": round(bundler_score, 3),
            },
        }


if __name__ == "__main__":
    # Test vector simulation
    radar = RugRadarScorer()
    sample_launch = {
        "mint_authority": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
        "freeze_authority": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
        "lp_burned_or_locked": False,
        "top_holders": [50000.0, 30000.0, 10000.0, 5000.0, 5000.0],
        "recent_txs": [{"slot": 245102901}, {"slot": 245102901}, {"slot": 245102902}],
        "block_age": 4,
    }
    result = radar.score_mint(sample_launch)
    import json
    print(json.dumps(result, indent=2))