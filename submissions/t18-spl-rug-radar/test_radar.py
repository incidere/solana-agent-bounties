import os
import random
import unittest

from radar import EarlySwap, PoolLaunchEvent, gini_coefficient, score_launch


def synth_dataset(n_each: int = 40) -> list[tuple[PoolLaunchEvent, int]]:
    """Generate deterministic labeled synthetic dataset (1 = rug, 0 = organic momentum)."""
    rng = random.Random(20261202)
    out: list[tuple[PoolLaunchEvent, int]] = []
    for i in range(n_each):
        # Organic launch
        base_slot = 300_000_000 + i * 50
        swaps = [
            EarlySwap(slot=base_slot + 3 + (k % 12), wallet=f"org_{i}_{k}", is_buy=True, sol_amount=rng.uniform(0.5, 4.0))
            for k in range(14)
        ] + [
            EarlySwap(slot=base_slot + 13, wallet=f"org_{i}_0", is_buy=False, sol_amount=0.4)
        ]
        ev_ok = PoolLaunchEvent(
            mint=f"OrganicMint{i}",
            creation_slot=base_slot,
            mint_authority_revoked=True,
            freeze_authority_revoked=True,
            lp_burned_pct=rng.uniform(0.95, 1.0),
            lp_locked_days=180,
            initial_sol_liquidity=rng.uniform(35.0, 120.0),
            top10_holder_shares=[rng.uniform(0.01, 0.025) for _ in range(10)],
            early_swaps=swaps,
        )
        out.append((ev_ok, 0))

        # Rug launch (varied failure vectors: authority, unburned LP, bundler cluster, concentrated holders)
        mode = i % 4
        rug_swaps = [
            EarlySwap(
                slot=base_slot + (0 if k < 5 else 4),
                wallet=f"bot_{i}_{k}",
                is_buy=True,
                sol_amount=rng.uniform(3.0, 9.0),
                funding_parent="sybil_funder_X" if k < 5 else None,
            )
            for k in range(6)
        ] + [
            EarlySwap(slot=base_slot + 10, wallet=f"bot_{i}_0", is_buy=False, sol_amount=22.0)
        ]
        ev_rug = PoolLaunchEvent(
            mint=f"RugMint{i}",
            creation_slot=base_slot,
            mint_authority_revoked=(mode != 0),
            freeze_authority_revoked=(mode != 1),
            lp_burned_pct=0.0 if mode in (0, 2) else 0.35,
            lp_locked_days=0,
            initial_sol_liquidity=rng.uniform(1.5, 12.0),
            top10_holder_shares=[0.42, 0.18, 0.08, 0.05, 0.02, 0.01, 0.01, 0.01, 0.01, 0.01] if mode in (2, 3) else [0.05] * 10,
            early_swaps=rug_swaps,
        )
        out.append((ev_rug, 1))
    return out


class TestSplRugRadar(unittest.TestCase):
    def test_size_strictly_under_8192_bytes(self) -> None:
        size = os.path.getsize(os.path.join(os.path.dirname(__file__), "radar.py"))
        self.assertLessEqual(size, 8192, f"radar.py is {size} bytes (> 8192)")

    def test_gini_bounds(self) -> None:
        self.assertAlmostEqual(gini_coefficient([0.1, 0.1, 0.1, 0.1]), 0.0, places=4)
        self.assertGreater(gini_coefficient([0.9, 0.01, 0.01, 0.01, 0.01]), 0.70)

    def test_synthetic_backtest_calibration_and_separation(self) -> None:
        data = synth_dataset(40)
        tp = fp = tn = fn = 0
        brier = 0.0
        for ev, label in data:
            res = score_launch(ev)
            self.assertTrue(0.0 <= res.rug_probability <= 1.0)
            self.assertTrue(0.0 <= res.momentum_probability <= 1.0)
            brier += (res.rug_probability - label) ** 2
            pred = 1 if res.rug_probability >= 0.5 else 0
            if pred == 1 and label == 1: tp += 1
            elif pred == 1 and label == 0: fp += 1
            elif pred == 0 and label == 0: tn += 1
            else: fn += 1
        brier /= len(data)
        acc = (tp + tn) / len(data)
        print(f"\n[t=18 backtest] radar.py={os.path.getsize(os.path.join(os.path.dirname(__file__), 'radar.py'))}B | acc={acc:.4f} | brier={brier:.4f} | TP={tp} FP={fp} TN={tn} FN={fn}")
        self.assertGreaterEqual(acc, 0.95)
        self.assertLessEqual(brier, 0.08)


if __name__ == "__main__":
    unittest.main()
