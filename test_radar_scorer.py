"""Backtest & unit tests for <=8KB Solana SPL mint radar_scorer (t=18)."""

from pathlib import Path
import pytest

from radar_scorer import MintLaunchEvent, compute_gini, score_launch


def test_file_size_under_8kb():
    size = Path(__file__).with_name("radar_scorer.py").stat().st_size
    assert size <= 8192, f"radar_scorer.py is {size} bytes (> 8192)"


def test_gini_bounds():
    assert compute_gini([100, 100, 100, 100]) == pytest.approx(0.0)
    assert compute_gini([0, 0, 0, 0, 0, 0, 0, 0, 0, 1000]) == pytest.approx(0.9)
    assert compute_gini([]) == 1.0


def test_clean_organic_launch_scores_low_rug_high_momentum():
    ev = MintLaunchEvent(
        mint="So11111111111111111111111111111111111111112",
        slot_delta=4,
        mint_authority_revoked=True,
        freeze_authority_revoked=True,
        top10_balances=[100, 95, 90, 88, 85, 80, 78, 75, 72, 70],
        lp_burned_pct=0.95,
        lp_locked_pct=0.05,
        same_slot_buy_txs=1,
        total_early_txs=40,
        unique_buyers=35,
    )
    res = score_launch(ev)
    assert 0.0 <= res.rug_probability < 0.15
    assert res.momentum_score > 0.70
    assert res.flags == ()


def test_obvious_rug_pull_scores_high_rug_with_all_flags():
    ev = MintLaunchEvent(
        mint="RugMint1111111111111111111111111111111111111",
        slot_delta=1,
        mint_authority_revoked=False,
        freeze_authority_revoked=False,
        top10_balances=[1, 1, 1, 1, 1, 1, 1, 1, 1, 9000],
        lp_burned_pct=0.0,
        lp_locked_pct=0.1,
        same_slot_buy_txs=12,
        total_early_txs=14,
        unique_buyers=2,
    )
    res = score_launch(ev)
    assert 0.90 < res.rug_probability <= 1.0
    assert res.momentum_score < 0.05
    assert set(res.flags) == {
        "MINT_AUTH_ACTIVE",
        "FREEZE_AUTH_ACTIVE",
        "HIGH_HOLDER_GINI",
        "UNSECURED_LP",
        "SLOT_BUNDLER_DETECTED",
    }


def test_slot_delta_validation():
    ev = MintLaunchEvent("M", 16, True, True, [10], 1.0, 0.0, 0, 1, 1)
    with pytest.raises(ValueError):
        score_launch(ev)
