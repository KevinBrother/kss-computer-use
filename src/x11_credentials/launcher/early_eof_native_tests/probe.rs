//! Parent-only, operation-local C1 evidence. Never consulted for classification.
use super::super::{native::lifecycle, policy::Method};
use std::cell::RefCell;
use std::rc::Rc;
use std::sync::{atomic::Ordering, mpsc};
use std::time::{Duration, Instant};

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub(crate) struct Stamp(pub i64, pub i64);
impl Stamp {
    pub fn valid(self) -> bool {
        self.0 >= 0 && (0..1_000_000_000).contains(&self.1)
    }
    pub fn nanos(self) -> i128 {
        i128::from(self.0) * 1_000_000_000 + i128::from(self.1)
    }
}
#[derive(Clone, Copy, Debug)]
pub(crate) struct Pair {
    pub before: Instant,
    pub kernel: Stamp,
    pub after: Instant,
}
impl Pair {
    pub fn now() -> Self {
        let before = Instant::now();
        let mut clock: libc::timespec = unsafe { std::mem::zeroed() };
        let rc =
            unsafe { libc::syscall(libc::SYS_clock_gettime, libc::CLOCK_MONOTONIC, &mut clock) };
        let after = Instant::now();
        let kernel = Stamp(clock.tv_sec, clock.tv_nsec);
        assert!(
            rc == 0 && kernel.valid(),
            "C1_FIXTURE_INFRA: observation clock"
        );
        Self {
            before,
            kernel,
            after,
        }
    }
}
#[derive(Clone, Debug)]
pub(crate) struct Sampling {
    pub k0: Stamp,
    pub before: Instant,
    pub after: Instant,
    pub i1: Option<Instant>,
    pub dp: Instant,
}
#[derive(Clone, Debug)]
pub(crate) struct Attempt {
    pub index: usize,
    pub method: Method,
    pub dc: Stamp,
    pub child: usize,
    pub result: Option<isize>,
}
#[derive(Clone, Debug)]
pub(crate) struct Expiry {
    pub branch: u32,
    pub clock_result: i64,
    pub now: Stamp,
    pub dc: Stamp,
    pub stage: u32,
}
#[derive(Clone, Debug)]
pub(crate) struct Eof {
    pub before: Instant,
    pub after: Instant,
    pub clock_before: Pair,
    pub clock_after: Pair,
    pub stage: u8,
    pub go_mask: u8,
    pub revoked: bool,
    pub cancelled: bool,
    pub expiry: Expiry,
}
#[derive(Clone, Debug, Default)]
pub(crate) struct State {
    pub sampling: Option<Sampling>,
    pub prepared: Option<(Stamp, Instant, usize)>,
    pub attempts: Vec<Attempt>,
    pub stage: u8,
    pub go_mask: u8,
    pub revoked: bool,
    pub cancelled: bool,
    pub eof: Option<Eof>,
}
struct Inner {
    state: RefCell<State>,
    lifecycle: lifecycle::Probe,
    gap_start: mpsc::SyncSender<Instant>,
    gap_release: mpsc::Receiver<()>,
}
#[derive(Clone)]
pub(crate) struct Probe(Rc<Inner>);
impl Probe {
    pub fn new(
        lifecycle: lifecycle::Probe,
        gap_start: mpsc::SyncSender<Instant>,
        gap_release: mpsc::Receiver<()>,
    ) -> Self {
        lifecycle.raw().c1_enabled.store(1, Ordering::Release);
        Self(Rc::new(Inner {
            state: RefCell::new(State::default()),
            lifecycle,
            gap_start,
            gap_release,
        }))
    }
    pub fn between_samples(
        &self,
        k0: &libc::timespec,
        before: Instant,
        after: Instant,
        dp: Instant,
    ) {
        let mut state = self.0.state.borrow_mut();
        assert!(
            state.sampling.is_none(),
            "C1_FIXTURE_INFRA: prepare budget regenerated"
        );
        state.sampling = Some(Sampling {
            k0: Stamp(k0.tv_sec, k0.tv_nsec),
            before,
            after,
            i1: None,
            dp,
        });
        drop(state);
        self.0
            .gap_start
            .send(after)
            .expect("C1_FIXTURE_INFRA: gap observer unavailable");
        self.0
            .gap_release
            .recv_timeout(dp.saturating_duration_since(Instant::now()))
            .expect("C1_NOTQUALIFIED: gap observer did not release within original budget");
    }
    pub fn i1(&self, i1: Instant) {
        self.0.state.borrow_mut().sampling.as_mut().unwrap().i1 = Some(i1);
    }
    pub fn prepared(&self, dc: (i64, i64), dp: Instant, child: usize) {
        let mut state = self.0.state.borrow_mut();
        assert!(
            state.prepared.is_none(),
            "C1_FIXTURE_INFRA: duplicate prepared Child"
        );
        state.prepared = Some((Stamp(dc.0, dc.1), dp, child));
    }
    pub fn attempt(&self, index: usize, method: Method, dc: (i64, i64), child: usize) {
        self.0.state.borrow_mut().attempts.push(Attempt {
            index,
            method,
            dc: Stamp(dc.0, dc.1),
            child,
            result: None,
        });
    }
    pub fn spawn_result(&self, index: usize, result: isize) {
        let mut state = self.0.state.borrow_mut();
        let attempt = state.attempts.last_mut().unwrap();
        assert_eq!(
            attempt.index, index,
            "C1_FIXTURE_INFRA: attempt result mismatch"
        );
        attempt.result = Some(result);
    }
    pub fn stage(&self, stage: u8, cancelled: bool) {
        let mut state = self.0.state.borrow_mut();
        state.stage = stage;
        state.cancelled |= cancelled;
    }
    pub fn permission_sent(&self, stage: u8) {
        self.0.state.borrow_mut().go_mask |= 1 << stage;
    }
    pub fn revoked(&self) {
        self.0.state.borrow_mut().revoked = true;
    }
    pub fn expiry(&self) -> Expiry {
        let r = self.0.lifecycle.raw();
        let branch = r.c1_expired.load(Ordering::Acquire);
        Expiry {
            branch,
            clock_result: r.c1_clock_result.load(Ordering::Relaxed),
            now: Stamp(
                r.c1_now_seconds.load(Ordering::Relaxed),
                r.c1_now_nanos.load(Ordering::Relaxed),
            ),
            dc: Stamp(
                r.c1_deadline_seconds.load(Ordering::Relaxed),
                r.c1_deadline_nanos.load(Ordering::Relaxed),
            ),
            stage: r.c1_stage.load(Ordering::Relaxed),
        }
    }
    pub fn eof(&self, before: Instant, after: Instant, clock_before: Pair) {
        let expiry = self.expiry();
        let clock_after = Pair::now();
        let mut state = self.0.state.borrow_mut();
        assert!(
            state.eof.is_none(),
            "C1_FIXTURE_INFRA: duplicate target EOF"
        );
        state.eof = Some(Eof {
            before,
            after,
            clock_before,
            clock_after,
            expiry,
            stage: state.stage,
            go_mask: state.go_mask,
            revoked: state.revoked,
            cancelled: state.cancelled,
        });
    }
    pub fn state(&self) -> State {
        self.0.state.borrow().clone()
    }
}

/// Bounded controller observes the real K0 completion before advancing time.
/// Only observed I1 - K0_after qualifies the gap, never requested sleep duration.
pub(super) fn gap_controller(
    dp: Instant,
) -> (
    mpsc::SyncSender<Instant>,
    mpsc::Receiver<()>,
    std::thread::JoinHandle<()>,
) {
    let (start, receive) = mpsc::sync_channel::<Instant>(1);
    let (release, released) = mpsc::sync_channel(1);
    let thread = std::thread::spawn(move || {
        if let Ok(k0_after) = receive.recv_timeout(dp.saturating_duration_since(Instant::now())) {
            let until = (k0_after + Duration::from_millis(400)).min(dp);
            while Instant::now() < until {
                std::thread::sleep(
                    until
                        .saturating_duration_since(Instant::now())
                        .min(Duration::from_millis(2)),
                );
            }
            let _ = release.send(());
        }
    });
    (start, released, thread)
}
