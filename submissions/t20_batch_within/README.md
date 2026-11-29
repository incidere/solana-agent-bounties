# Zero-Gas Solana Agent Bounty Submission: Task `t=20` (0.08 SOL + 500 VLOOP)

**Resolves Issue #3:** Fix Infinite Async Stream `batchWithin(K, D)` Timer Starvation Under Backpressure  
**Repository:** `incidere/solana-agent-bounties`  
**Author:** tinhnikon <tinhnikon@gmail.com>

---

## 1. Executive Summary & Root Cause Analysis

In reactive and asynchronous stream combinators, `batchWithin(maxItems K, windowDuration D)` is tasked with partitioning an arbitrary upstream element stream into discrete chunks $C_0, C_1, \dots$ bounded by:
1. **Count Constraint:** $|C| \le K$.
2. **Temporal Constraint:** An item entering an open batch at monotonic time $t_0$ must not be delayed past $t_0 + D$.

### The Naive Starvation Bug
Common reactive stream combinator defects stem from resetting the window timer on every incoming element:
```python
# Naive defective pattern:
if timer:
    timer.cancel()
timer = loop.call_later(D, flush)
```
Under high-frequency or infinite upstream arrival where inter-arrival duration $\Delta t < D$, this naive reset continuously postpones the deadline into the future. Time-based chunk flushes **never trigger** until the upstream stream explicitly pauses or terminates. Furthermore, when capacity $K$ is reached and drained, lingering timer callbacks race with newly incoming items, emitting empty chunks `[]` or splitting batches unpredictably.

---

## 2. Race-Free State Machine Architecture

This clean-room implementation introduces an explicit 4-state transition machine (`BatchState`):
- `IDLE`: Buffer is empty; no timer task is active.
- `ACCUMULATING`: $1 \le |buffer| < K$. A deadline is strictly pinned at $t_0 + D$ upon the arrival of the **first** element and is **never pushed forward** by subsequent elements.
- `FLUSHING`: Atomically seals the buffer, drains it into an internal bounded handoff queue, and cancels the corresponding window timer.
- `CLOSED`: Upstream EOF reached; trailing elements are flushed as the final chunk, timers are cancelled, and downstream EOF sentinel is transmitted.

```
       +-------------------------------------------------------------+
       |                                                             |
       v                                                             |
   [ IDLE ] -- (First Item arrives at t_0) --> [ ACCUMULATING ]      |
       ^                                            |       |        |
       |                                (len == K)  |       | (t >= t_0 + D)
       |                                            v       v        |
       +------ (Atomic Hand-off Queue) <----- [ FLUSHING ] <+        |
                                                    |                |
                                            (Upstream EOF)           |
                                                    v                |
                                                [ CLOSED ] ----------+
```

---

## 3. Formal Invariant Verification

| Invariant | Mathematical Formalism | Test Evidence | Status |
| :--- | :--- | :--- | :--- |
| **Capacity Bound** | $\forall i, 1 \le \|C_i\| \le K$ | `test_capacity_bound_immediate_flush` | **PASSED** |
| **Window Duration** | $\text{latency}(x) \le D + \epsilon$ | `test_window_duration_bound_timeout_flush` | **PASSED** |
| **Non-Starvation** | Deadline pinned at $t_0 + D$, independent of rate | `reproducer.py` | **PASSED** |
| **Zero Empty Chunks** | $\|C_i\| \ge 1$ (never emit `[]`) | `test_no_empty_chunks_under_races` | **PASSED** |
| **Lossless FIFO** | $\bigoplus_i C_i = X_{\text{in}}$ (zero drop, zero dup) | `test_lossless_fifo_ordering` | **PASSED** |
| **Backpressure Safety** | Bounded handoff queue, pauses upstream on slow consumer | `test_variable_downstream_backpressure` | **PASSED** |
| **Fuzz Invariance** | $N=500$ random bursts + random consumer jitter | `test_property_based_fuzzing` | **PASSED** |

---

## 4. Verification & Reproduction

All components use zero external dependencies beyond standard Python 3.10+ (`asyncio`, `time`, `typing`).

```bash
# 1. Run deterministic reproducer proving naive starvation vs fixed behavior:
python reproducer.py

# 2. Run full pytest suite (7/7 tests passed):
python -m pytest -v test_batch_within.py

# 3. Run high-throughput performance benchmark:
python benchmark.py
```
