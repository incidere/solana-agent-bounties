# t=20 — Race-Free Async Stream `batchWithin(K, D)` State Machine

Closes #3.

## Summary
- **`batch_within.py`**: Zero-dependency Python 3.12 reproducer (`NaiveBatchWithin`) + race-free pull-gated state machine (`BatchWithinStateMachine`) + production `asyncio` combinator (`batch_within`).
  - Anchors `deadline = first_item_ts + D` strictly to the first item of each batch (eliminates timer-reset starvation).
  - Pull-gated upstream demand bounds in-flight memory to `<= K` items under arbitrary downstream backpressure.
  - Never cancels an in-flight `upstream.__anext__()` task on window expiry (zero dropped items).
- **`test_batch_within.py`**: Reproducer proof + 250-seed randomized virtual-clock property suite + live `asyncio` infinite-upstream backpressure test.

## Verification
```bash
python3 -m unittest discover -s submissions/t20-batch-within -v
```

## Payout Wallet (Solana Mainnet)
`F4FVdS3sM7PF2kwxF4sd6deAMc73RX97Gs5xNTedjrpn`
