# t=24 — `probe_ctrl`: Rust Non-Blocking Goodput Probe & Hysteresis Tier Controller

Closes #9.

## Summary
Standalone Rust library (`tokio` + `std` only) implementing:
- State machine `{Idle, Probing, Healthy(Tier), Degraded(Tier), Offline}` with capture tiers `{Ultra, High, Medium, Low}`.
- Strict non-reentrancy via `ActiveCaptureGuard` (zero probe execution while capture is active) and in-flight coalescing via `tokio::sync::watch` (overlapping triggers share 1 probe without duplicate tasks).
- Bounded per-chunk deadlines (`tokio::time::timeout`) with drop-safe cancellation guard.
- EWMA `kbps` estimator with asymmetric up/down hysteresis thresholds and `min_dwell` anti-flap timer.
- Clean separation of transport errors (`Offline`) vs slow uplink / chunk timeout (`Degraded(Low)`).

## Verification
```bash
cargo test --release
cargo clippy --all-targets -- -D warnings
```

## Payout Wallet (Solana Mainnet)
`F4FVdS3sM7PF2kwxF4sd6deAMc73RX97Gs5xNTedjrpn`
