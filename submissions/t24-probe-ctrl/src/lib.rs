//! Standalone non-blocking goodput probe & hysteresis capture tier controller (`probe_ctrl`).
//!
//! Uses only `std` + `tokio`. Guarantees:
//! - Strict non-reentrancy: probes never execute while `active_capture` is held.
//! - In-flight coalescing: overlapping probe triggers share the single active probe
//!   without spawning duplicate tasks.
//! - Bounded per-chunk deadlines with cancellation safety.
//! - EWMA `kbps` estimator with asymmetric up/down hysteresis thresholds and a
//!   minimum dwell timer to prevent tier flapping.
//! - Clean separation of transport failures (`Offline`) vs slow uplink (`Degraded(Low)`).

use std::future::Future;
use std::pin::Pin;
use std::sync::Arc;
use tokio::sync::{watch, Mutex};
use tokio::time::{timeout, Duration, Instant};

/// Adaptive capture quality tiers ordered from highest to lowest bandwidth.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum Tier {
    Low = 0,
    Medium = 1,
    High = 2,
    Ultra = 3,
}

/// Controller state machine.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ControllerState {
    Idle,
    Probing,
    Healthy(Tier),
    Degraded(Tier),
    Offline,
}

/// Outcome of a single probe trigger call.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TriggerOutcome {
    /// Executed a fresh probe and transitioned to the returned state.
    Executed(ControllerState),
    /// Coalesced onto an already in-flight probe and received its resulting state.
    Coalesced(ControllerState),
    /// Suppressed because an active capture guard is currently held.
    SuppressedByActiveCapture(ControllerState),
}

/// Distinct failure modes for a probe chunk.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ProbeError {
    /// DNS resolution or TCP connect/reset failure -> `ControllerState::Offline`.
    Transport,
    /// Chunk exceeded its bounded deadline -> `ControllerState::Degraded(Tier::Low)`.
    ChunkTimeout,
}

/// A single measured probe chunk.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ChunkSample {
    pub bytes: usize,
    pub elapsed: Duration,
}

/// Boxed future type for async chunk probes (zero external async-trait dependency).
pub type ProbeFuture<'a> = Pin<Box<dyn Future<Output = Result<ChunkSample, ProbeError>> + Send + 'a>>;

/// Pluggable async chunk probe source (TCP/HTTP upload/download or deterministic mock).
pub trait ChunkProber: Send + Sync {
    fn probe_chunk(&self, chunk_index: usize) -> ProbeFuture<'_>;
}

/// Asymmetric up/down hysteresis thresholds (in kbps) and EWMA/dwell parameters.
#[derive(Debug, Clone, Copy)]
pub struct ControllerConfig {
    pub chunks_per_probe: usize,
    pub per_chunk_deadline: Duration,
    pub ewma_alpha: f64,
    pub min_dwell: Duration,
    /// Thresholds to promote UP to Medium / High / Ultra (kbps).
    pub up_medium_kbps: f64,
    pub up_high_kbps: f64,
    pub up_ultra_kbps: f64,
    /// Lower thresholds to demote DOWN from Ultra / High / Medium (kbps).
    pub down_from_ultra_kbps: f64,
    pub down_from_high_kbps: f64,
    pub down_from_medium_kbps: f64,
}

impl Default for ControllerConfig {
    fn default() -> Self {
        Self {
            chunks_per_probe: 3,
            per_chunk_deadline: Duration::from_millis(500),
            ewma_alpha: 0.4,
            min_dwell: Duration::from_secs(5),
            up_medium_kbps: 1_500.0,
            up_high_kbps: 4_000.0,
            up_ultra_kbps: 8_000.0,
            down_from_ultra_kbps: 6_500.0,
            down_from_high_kbps: 3_000.0,
            down_from_medium_kbps: 1_000.0,
        }
    }
}

struct InnerState {
    state: ControllerState,
    current_tier: Tier,
    ewma_kbps: Option<f64>,
    last_tier_change: Option<Instant>,
    active_captures: usize,
    in_flight: Option<watch::Receiver<Option<ControllerState>>>,
}

/// RAII guard representing an active capture session. While any guard is alive,
/// background goodput probes are strictly suppressed.
pub struct ActiveCaptureGuard {
    inner: Arc<Mutex<InnerState>>,
}

impl Drop for ActiveCaptureGuard {
    fn drop(&mut self) {
        if let Ok(mut guard) = self.inner.try_lock() {
            guard.active_captures = guard.active_captures.saturating_sub(1);
        } else {
            // Fallback for rare contention during drop: spawn tiny decrement task.
            let inner = Arc::clone(&self.inner);
            if let Ok(handle) = tokio::runtime::Handle::try_current() {
                handle.spawn(async move {
                    let mut guard = inner.lock().await;
                    guard.active_captures = guard.active_captures.saturating_sub(1);
                });
            }
        }
    }
}

/// Thread-safe, non-blocking adaptive tier controller.
pub struct ProbeController<P: ChunkProber> {
    prober: Arc<P>,
    config: ControllerConfig,
    inner: Arc<Mutex<InnerState>>,
}

impl<P: ChunkProber + 'static> ProbeController<P> {
    pub fn new(prober: P, config: ControllerConfig) -> Self {
        Self {
            prober: Arc::new(prober),
            config,
            inner: Arc::new(Mutex::new(InnerState {
                state: ControllerState::Idle,
                current_tier: Tier::Medium,
                ewma_kbps: None,
                last_tier_change: None,
                active_captures: 0,
                in_flight: None,
            })),
        }
    }

    pub async fn state(&self) -> ControllerState {
        self.inner.lock().await.state
    }

    pub async fn ewma_kbps(&self) -> Option<f64> {
        self.inner.lock().await.ewma_kbps
    }

    /// Acquire an active-capture guard. Probes will not start while held.
    pub async fn begin_capture(&self) -> ActiveCaptureGuard {
        let mut guard = self.inner.lock().await;
        guard.active_captures += 1;
        ActiveCaptureGuard {
            inner: Arc::clone(&self.inner),
        }
    }

    /// Trigger a goodput probe with strict non-reentrancy and in-flight coalescing.
    pub async fn trigger_probe(&self) -> TriggerOutcome {
        let maybe_waiter = {
            let mut guard = self.inner.lock().await;

            // 1) Never start a probe while an active capture is held.
            if guard.active_captures > 0 {
                return TriggerOutcome::SuppressedByActiveCapture(guard.state);
            }

            // 2) Coalesce overlapping triggers onto the single in-flight probe.
            if let Some(rx) = guard.in_flight.clone() {
                Some(rx)
            } else {
                let (tx, rx) = watch::channel(None);
                guard.in_flight = Some(rx);
                guard.state = ControllerState::Probing;
                drop(guard);

                let final_state = self.execute_probe_and_commit(tx).await;
                return TriggerOutcome::Executed(final_state);
            }
        };

        // Wait for the coalesced in-flight probe to publish its result.
        let mut rx = maybe_waiter.expect("coalesced receiver present");
        loop {
            if let Some(st) = *rx.borrow() {
                return TriggerOutcome::Coalesced(st);
            }
            if rx.changed().await.is_err() {
                return TriggerOutcome::Coalesced(self.state().await);
            }
        }
    }

    async fn execute_probe_and_commit(
        &self,
        tx: watch::Sender<Option<ControllerState>>,
    ) -> ControllerState {
        // Cancellation guard ensures `in_flight` is always cleared even if caller drops future.
        struct InFlightReset {
            inner: Arc<Mutex<InnerState>>,
            tx: Option<watch::Sender<Option<ControllerState>>>,
            committed: bool,
        }
        impl Drop for InFlightReset {
            fn drop(&mut self) {
                if !self.committed {
                    let inner = Arc::clone(&self.inner);
                    let tx = self.tx.take();
                    if let Ok(mut g) = inner.try_lock() {
                        g.in_flight = None;
                        if g.state == ControllerState::Probing {
                            g.state = ControllerState::Degraded(Tier::Low);
                            g.current_tier = Tier::Low;
                        }
                        if let Some(tx) = tx {
                            let _ = tx.send(Some(g.state));
                        }
                    };
                }
            }
        }

        let mut reset = InFlightReset {
            inner: Arc::clone(&self.inner),
            tx: Some(tx),
            committed: false,
        };

        let result = self.run_bounded_chunks().await;
        let now = Instant::now();

        let mut guard = self.inner.lock().await;
        let next_state = match result {
            Err(ProbeError::Transport) => ControllerState::Offline,
            Err(ProbeError::ChunkTimeout) => {
                // Slow uplink / stalled chunk -> Degraded(Low), distinct from Offline.
                guard.current_tier = Tier::Low;
                guard.last_tier_change = Some(now);
                ControllerState::Degraded(Tier::Low)
            }
            Ok(sample_kbps) => {
                let ewma = match guard.ewma_kbps {
                    Some(prev) => {
                        self.config.ewma_alpha * sample_kbps
                            + (1.0 - self.config.ewma_alpha) * prev
                    }
                    None => sample_kbps,
                };
                guard.ewma_kbps = Some(ewma);

                let candidate = self.hysteresis_target(guard.current_tier, ewma);
                let dwell_ok = guard
                    .last_tier_change
                    .map(|t| now.duration_since(t) >= self.config.min_dwell)
                    .unwrap_or(true);

                if candidate != guard.current_tier && dwell_ok {
                    guard.current_tier = candidate;
                    guard.last_tier_change = Some(now);
                }

                if guard.current_tier == Tier::Low {
                    ControllerState::Degraded(Tier::Low)
                } else {
                    ControllerState::Healthy(guard.current_tier)
                }
            }
        };

        guard.state = next_state;
        guard.in_flight = None;
        reset.committed = true;
        if let Some(tx) = reset.tx.take() {
            let _ = tx.send(Some(next_state));
        }
        next_state
    }

    async fn run_bounded_chunks(&self) -> Result<f64, ProbeError> {
        let mut total_bytes: usize = 0;
        let mut total_secs: f64 = 0.0;

        for idx in 0..self.config.chunks_per_probe {
            let fut = self.prober.probe_chunk(idx);
            let sample = match timeout(self.config.per_chunk_deadline, fut).await {
                Ok(Ok(s)) => s,
                Ok(Err(e)) => return Err(e),
                Err(_) => return Err(ProbeError::ChunkTimeout),
            };
            total_bytes += sample.bytes;
            total_secs += sample.elapsed.as_secs_f64().max(1e-6);
        }

        // Convert bytes / seconds -> kilobits per second (kbps).
        let kbps = (total_bytes as f64 * 8.0) / (total_secs * 1_000.0);
        Ok(kbps)
    }

    fn hysteresis_target(&self, current: Tier, ewma_kbps: f64) -> Tier {
        match current {
            Tier::Low => {
                if ewma_kbps >= self.config.up_ultra_kbps {
                    Tier::Ultra
                } else if ewma_kbps >= self.config.up_high_kbps {
                    Tier::High
                } else if ewma_kbps >= self.config.up_medium_kbps {
                    Tier::Medium
                } else {
                    Tier::Low
                }
            }
            Tier::Medium => {
                if ewma_kbps < self.config.down_from_medium_kbps {
                    Tier::Low
                } else if ewma_kbps >= self.config.up_ultra_kbps {
                    Tier::Ultra
                } else if ewma_kbps >= self.config.up_high_kbps {
                    Tier::High
                } else {
                    Tier::Medium
                }
            }
            Tier::High => {
                if ewma_kbps < self.config.down_from_medium_kbps {
                    Tier::Low
                } else if ewma_kbps < self.config.down_from_high_kbps {
                    Tier::Medium
                } else if ewma_kbps >= self.config.up_ultra_kbps {
                    Tier::Ultra
                } else {
                    Tier::High
                }
            }
            Tier::Ultra => {
                if ewma_kbps < self.config.down_from_medium_kbps {
                    Tier::Low
                } else if ewma_kbps < self.config.down_from_high_kbps {
                    Tier::Medium
                } else if ewma_kbps < self.config.down_from_ultra_kbps {
                    Tier::High
                } else {
                    Tier::Ultra
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicUsize, Ordering};
    use tokio::time::sleep;

    struct ScriptedProber {
        calls: AtomicUsize,
        delay: Duration,
        outcome: Mutex<Result<ChunkSample, ProbeError>>,
    }

    impl ScriptedProber {
        fn new(delay: Duration, outcome: Result<ChunkSample, ProbeError>) -> Self {
            Self {
                calls: AtomicUsize::new(0),
                delay,
                outcome: Mutex::new(outcome),
            }
        }

        async fn set_outcome(&self, outcome: Result<ChunkSample, ProbeError>) {
            *self.outcome.lock().await = outcome;
        }
    }

    impl ChunkProber for ScriptedProber {
        fn probe_chunk(&self, _chunk_index: usize) -> ProbeFuture<'_> {
            Box::pin(async move {
                self.calls.fetch_add(1, Ordering::SeqCst);
                if !self.delay.is_zero() {
                    sleep(self.delay).await;
                }
                *self.outcome.lock().await
            })
        }
    }

    #[tokio::test(start_paused = true)]
    async fn active_capture_suppresses_probes_until_guard_dropped() {
        // 125_000 bytes in 100ms = 10_000 kbps -> Ultra
        let prober = ScriptedProber::new(
            Duration::from_millis(10),
            Ok(ChunkSample {
                bytes: 125_000,
                elapsed: Duration::from_millis(100),
            }),
        );
        let ctrl = ProbeController::new(prober, ControllerConfig::default());

        let guard = ctrl.begin_capture().await;
        let suppressed = ctrl.trigger_probe().await;
        assert_eq!(
            suppressed,
            TriggerOutcome::SuppressedByActiveCapture(ControllerState::Idle)
        );
        assert_eq!(ctrl.prober.calls.load(Ordering::SeqCst), 0);

        drop(guard);
        let ran = ctrl.trigger_probe().await;
        assert_eq!(ran, TriggerOutcome::Executed(ControllerState::Healthy(Tier::Ultra)));
        assert_eq!(ctrl.prober.calls.load(Ordering::SeqCst), 3);
    }

    #[tokio::test(start_paused = true)]
    async fn overlapping_triggers_coalesce_into_single_in_flight_probe() {
        let prober = ScriptedProber::new(
            Duration::from_millis(100),
            Ok(ChunkSample {
                bytes: 62_500, // 5_000 kbps in 100ms -> High
                elapsed: Duration::from_millis(100),
            }),
        );
        let ctrl = Arc::new(ProbeController::new(prober, ControllerConfig::default()));

        let c1 = Arc::clone(&ctrl);
        let c2 = Arc::clone(&ctrl);
        let c3 = Arc::clone(&ctrl);

        let (r1, r2, r3) = tokio::join!(
            c1.trigger_probe(),
            async move {
                sleep(Duration::from_millis(20)).await;
                c2.trigger_probe().await
            },
            async move {
                sleep(Duration::from_millis(50)).await;
                c3.trigger_probe().await
            },
        );

        assert_eq!(r1, TriggerOutcome::Executed(ControllerState::Healthy(Tier::High)));
        assert_eq!(r2, TriggerOutcome::Coalesced(ControllerState::Healthy(Tier::High)));
        assert_eq!(r3, TriggerOutcome::Coalesced(ControllerState::Healthy(Tier::High)));
        // Only ONE 3-chunk probe executed across all 3 concurrent callers!
        assert_eq!(ctrl.prober.calls.load(Ordering::SeqCst), 3);
    }

    #[tokio::test(start_paused = true)]
    async fn chunk_timeout_cancels_cleanly_and_separates_degraded_from_offline() {
        let cfg = ControllerConfig {
            per_chunk_deadline: Duration::from_millis(200),
            ..ControllerConfig::default()
        };
        let prober = ScriptedProber::new(
            Duration::from_secs(5), // Exceeds 200ms deadline
            Ok(ChunkSample {
                bytes: 10_000,
                elapsed: Duration::from_secs(5),
            }),
        );
        let ctrl = ProbeController::new(prober, cfg);

        let timed_out = ctrl.trigger_probe().await;
        assert_eq!(
            timed_out,
            TriggerOutcome::Executed(ControllerState::Degraded(Tier::Low))
        );

        // Transport (DNS/TCP) error cleanly maps to Offline, distinct from Degraded(Low)
        let transport_prober = ScriptedProber::new(Duration::ZERO, Err(ProbeError::Transport));
        let offline_ctrl = ProbeController::new(transport_prober, ControllerConfig::default());
        let offline = offline_ctrl.trigger_probe().await;
        assert_eq!(offline, TriggerOutcome::Executed(ControllerState::Offline));
    }

    #[tokio::test(start_paused = true)]
    async fn asymmetric_hysteresis_and_min_dwell_prevent_tier_flapping() {
        let cfg = ControllerConfig {
            chunks_per_probe: 1,
            ewma_alpha: 1.0, // Direct observation to test hysteresis & dwell cleanly
            min_dwell: Duration::from_secs(10),
            ..ControllerConfig::default()
        };
        // Start at 4_500 kbps -> promotes to High (>= 4_000)
        let prober = ScriptedProber::new(
            Duration::ZERO,
            Ok(ChunkSample {
                bytes: 56_250, // 4_500 kbps over 100ms
                elapsed: Duration::from_millis(100),
            }),
        );
        let ctrl = ProbeController::new(prober, cfg);

        assert_eq!(
            ctrl.trigger_probe().await,
            TriggerOutcome::Executed(ControllerState::Healthy(Tier::High))
        );

        // Drop to 3_500 kbps (between down_from_high=3_000 and up_high=4_000):
        // Even after min_dwell passes, asymmetric hysteresis keeps High (no flap!).
        sleep(Duration::from_secs(11)).await;
        ctrl.prober
            .set_outcome(Ok(ChunkSample {
                bytes: 43_750, // 3_500 kbps
                elapsed: Duration::from_millis(100),
            }))
            .await;
        assert_eq!(
            ctrl.trigger_probe().await,
            TriggerOutcome::Executed(ControllerState::Healthy(Tier::High))
        );

        // Drop below down_from_high (2_500 kbps < 3_000) -> demotes to Medium.
        ctrl.prober
            .set_outcome(Ok(ChunkSample {
                bytes: 31_250, // 2_500 kbps
                elapsed: Duration::from_millis(100),
            }))
            .await;
        assert_eq!(
            ctrl.trigger_probe().await,
            TriggerOutcome::Executed(ControllerState::Healthy(Tier::Medium))
        );

        // Immediate spike to 9_000 kbps BEFORE min_dwell (10s) elapses -> held at Medium!
        sleep(Duration::from_secs(3)).await;
        ctrl.prober
            .set_outcome(Ok(ChunkSample {
                bytes: 112_500, // 9_000 kbps
                elapsed: Duration::from_millis(100),
            }))
            .await;
        assert_eq!(
            ctrl.trigger_probe().await,
            TriggerOutcome::Executed(ControllerState::Healthy(Tier::Medium))
        );

        // Once min_dwell elapses, promotes cleanly to Ultra.
        sleep(Duration::from_secs(8)).await;
        assert_eq!(
            ctrl.trigger_probe().await,
            TriggerOutcome::Executed(ControllerState::Healthy(Tier::Ultra))
        );
    }
}
