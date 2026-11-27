//! Real prepare -> spawn -> marker -> transport C1 regression, no classification fix.
mod eof_negative_tests;
mod isolation;
pub(super) mod probe;
mod termination;
use super::native::{
    fixture::{Event, Mode, Probe as Checkpoints, Stage},
    lifecycle::Probe as Lifecycle,
};
use super::policy::{self, Method};
use crate::x11_credentials::{Cleanup, FailureKind, Request};
use probe::{Pair, Probe, Stamp, State};
use std::os::fd::{AsRawFd, OwnedFd};
use std::sync::atomic::Ordering;
use std::time::{Duration, Instant};

const COOKIE: [u8; 16] = [0x6b; 16];
struct Authority(std::path::PathBuf);
impl Authority {
    fn new() -> Self {
        let dir = std::env::temp_dir().join(format!("credential-c1-{}", std::process::id()));
        std::fs::create_dir(&dir).expect("C1_FIXTURE_INFRA: owned authority directory");
        let mut bytes = 256u16.to_be_bytes().to_vec();
        for field in [
            &b"c1-host"[..],
            &b"100001"[..],
            &b"MIT-MAGIC-COOKIE-1"[..],
            &COOKIE[..],
        ] {
            bytes.extend_from_slice(&(field.len() as u16).to_be_bytes());
            bytes.extend_from_slice(field);
        }
        std::fs::write(dir.join("authority"), bytes)
            .expect("C1_FIXTURE_INFRA: synthetic authority");
        Self(dir)
    }
}
impl Drop for Authority {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}
fn stage_number(stage: Stage) -> u8 {
    match stage {
        Stage::StartupGate => 1,
        Stage::BeforeRead => 2,
        Stage::BeforeFrame => 3,
    }
}
fn sampling(state: &State, dp: Instant) -> Stamp {
    let samples = state
        .sampling
        .as_ref()
        .expect("C1_NOTQUALIFIED: no real prepare samples");
    let (dc, prepared_dp, child) = state
        .prepared
        .expect("C1_NOTQUALIFIED: actual Child missing");
    let i1 = samples.i1.expect("C1_NOTQUALIFIED: actual I1 missing");
    assert!(
        samples.k0.valid() && dc.valid() && samples.before <= samples.after && samples.after <= i1,
        "C1_NOTQUALIFIED: invalid actual clock sample"
    );
    let gap = i1.duration_since(samples.after);
    assert!(
        gap >= Duration::from_millis(250) && gap <= Duration::from_millis(650),
        "C1_NOTQUALIFIED: actual K0-to-I1 gap out of bounds: {gap:?}"
    );
    assert!(
        samples.dp == dp && prepared_dp == dp && i1 < dp && child != 0,
        "C1_NOTQUALIFIED: original parent budget changed/expired"
    );
    assert_eq!(
        dc.nanos(),
        samples.k0.nanos() + dp.duration_since(i1).as_nanos() as i128,
        "C1_NOTQUALIFIED: Child deadline not actual K0+(Dp-I1)"
    );
    assert!(
        !state.attempts.is_empty() && state.attempts.len() <= 2,
        "C1_NOTQUALIFIED: attempt count"
    );
    for a in &state.attempts {
        assert!(
            a.dc == dc
                && a.child == child
                && a.result.is_some()
                && a.index == if a.method == Method::Clone3 { 0 } else { 1 },
            "C1_NOTQUALIFIED: attempt regenerated/mismatched deadline"
        );
    }
    let positives = state
        .attempts
        .iter()
        .filter(|a| a.result.is_some_and(|n| n > 0))
        .count();
    assert_eq!(
        positives, 1,
        "C1_NOTQUALIFIED: require exactly one actual child"
    );
    if state.attempts.len() == 2 {
        assert!(
            state.attempts[0].method == Method::Clone3
                && matches!(state.attempts[0].result, Some(n) if n == -(libc::ENOSYS as isize) || n == -(libc::EPERM as isize) || n == -(libc::EACCES as isize))
                && state.attempts[1].method == Method::Legacy,
            "C1_NOTQUALIFIED: invalid actual fallback"
        );
    }
    println!("C1_SAMPLING k0={:?} k0_bracket_ns={} i1_gap_ns={} remaining_i1_ns={} dc={dc:?} attempts={:?}",
        samples.k0, samples.after.duration_since(samples.before).as_nanos(), gap.as_nanos(), dp.duration_since(i1).as_nanos(), state.attempts);
    println!(
        "C1_SAMPLE_INSTANTS k0_before={:?} k0_after={:?} i1={i1:?} original_dp={dp:?}",
        samples.before, samples.after
    );
    dc
}
fn stage_window(pair: Pair, dc: Stamp, dp: Instant) {
    let parent = dp
        .checked_duration_since(pair.after)
        .expect("C1_NOTQUALIFIED: target stage after Dp");
    let child = dc.nanos() - pair.kernel.nanos();
    assert!(
        pair.before <= pair.after
            && child > 0
            && parent.as_nanos() > 250_000_000
            && parent.as_nanos() as i128 - child >= 250_000_000,
        "C1_NOTQUALIFIED: target stage has no positive original budgets / measured gap"
    );
    println!("C1_STAGE_WINDOW parent_remaining_ns={} child_remaining_ns={child} measured_gap_lower_ns={}",
        parent.as_nanos(), parent.as_nanos() as i128 - child);
}
fn exited(fd: &OwnedFd) -> bool {
    for _ in 0..4 {
        let mut p = libc::pollfd {
            fd: fd.as_raw_fd(),
            events: libc::POLLIN,
            revents: 0,
        };
        let rc = unsafe { libc::poll(&mut p, 1, 0) };
        if rc < 0 && std::io::Error::last_os_error().raw_os_error() == Some(libc::EINTR) {
            continue;
        }
        assert!(
            rc >= 0 && p.revents & !(libc::POLLIN | libc::POLLHUP) == 0,
            "C1_FIXTURE_INFRA: exact pidfd readiness unavailable"
        );
        return rc == 1 && p.revents & libc::POLLIN != 0;
    }
    panic!("C1_FIXTURE_INFRA: interrupted pidfd observation");
}
fn positive_reap(lifecycle: &Lifecycle, fd: &OwnedFd, pid: i32, dp: Instant) {
    let until = (Instant::now() + Duration::from_millis(250)).min(dp);
    while lifecycle.raw().positive_reaps.load(Ordering::Acquire) == 0 && Instant::now() < until {
        std::thread::sleep(Duration::from_millis(1));
    }
    assert_eq!(
        lifecycle.raw().positive_reaps.load(Ordering::Acquire),
        1,
        "C1_NOTQUALIFIED: positive product reap missing before bounded cleanup cutoff"
    );
    assert!(exited(fd), "C1_NOTQUALIFIED: actual child pidfd not exited");
    let mut info: libc::siginfo_t = unsafe { std::mem::zeroed() };
    let rc = unsafe {
        libc::waitid(
            libc::P_PID,
            pid as u32,
            &mut info,
            libc::WEXITED | libc::WNOHANG | libc::WNOWAIT,
        )
    };
    assert!(
        rc == -1 && std::io::Error::last_os_error().raw_os_error() == Some(libc::ECHILD),
        "C1_NOTQUALIFIED: exact child not already positively reaped by product"
    );
    println!("C1_REAP child_pid={pid} positive_product_reaps=1 pidfd_exited=true exact_pid_echild=true observer_kill=false");
}
fn scenario(target: Option<Stage>) {
    let file = Authority::new();
    let path = file.0.join("authority");
    let lifecycle = Lifecycle::new(0, 0); // Never hold the target child's permission loop.
    let owner = super::ready_owner().expect("C1_FIXTURE_INFRA: real owner/reaper");
    let receipt = termination::Receipt::install();
    let started = Instant::now();
    let dp = started + Duration::from_secs(2); // The only product budget.
    let (gap_start, gap_release, gap_thread) = probe::gap_controller(dp);
    let probe = Probe::new(lifecycle.clone(), gap_start, gap_release);
    let tid = unsafe { libc::syscall(libc::SYS_gettid) } as i32;
    let mut observations = Vec::new();
    let mut pidfd = None;
    let mut observer = |event: Event<'_>| {
        let pair = Pair::now();
        observations.push((event.stage, pair, event.method, event.clone3_errno));
        if target.unwrap_or(Stage::BeforeFrame) == event.stage {
            assert!(pidfd.is_none(), "C1_FIXTURE_INFRA: duplicate target stage");
            pidfd = Some(
                event
                    .pidfd
                    .try_clone_to_owned()
                    .expect("C1_FIXTURE_INFRA: stable pidfd"),
            );
        }
    };
    let mut checkpoints = Checkpoints {
        mode: Mode::Auto,
        parent_observer: &mut observer,
        pause: target,
    };
    let result = policy::run(
        &mut super::native::Native::with_early_eof(
            &mut checkpoints,
            lifecycle.clone(),
            probe.clone(),
        ),
        owner,
        Request {
            authority_path: Some(&path),
            hostname: b"c1-host",
            display_number: "100001",
        },
        dp,
    );
    let returned = Pair::now();
    let controller_cutoff = (Instant::now() + Duration::from_millis(50)).min(dp);
    while !gap_thread.is_finished() && Instant::now() < controller_cutoff {
        std::thread::sleep(Duration::from_millis(1));
    }
    assert!(
        gap_thread.is_finished(),
        "C1_FIXTURE_INFRA: gap controller completion"
    );
    gap_thread
        .join()
        .expect("C1_FIXTURE_INFRA: gap controller panic");
    let state = probe.state();
    let dc = sampling(&state, dp);
    assert!(
        returned.after < dp,
        "C1_NOTQUALIFIED: parent result did not return before original Dp"
    );
    let target_stage = target.unwrap_or(Stage::BeforeFrame);
    let expected_stage = stage_number(target_stage);
    let selected = observations
        .iter()
        .find(|o| o.0 == target_stage)
        .expect("C1_NOTQUALIFIED: target native marker never arrived");
    stage_window(selected.1, dc, dp);
    let pid = lifecycle.raw().child_pid.load(Ordering::Acquire);
    assert!(
        pid > 0
            && state
                .attempts
                .iter()
                .any(|a| a.result == Some(pid as isize) && a.method == selected.2)
            && lifecycle.raw().creator_tid.load(Ordering::Acquire) == tid,
        "C1_NOTQUALIFIED: actual child/creator/attempt mismatch"
    );
    let fd = pidfd.expect("C1_NOTQUALIFIED: stable target pidfd missing");
    let cause_cutoff = (Instant::now() + Duration::from_millis(100)).min(dp);
    while receipt.for_pid(pid).is_none() && Instant::now() < cause_cutoff {
        std::thread::sleep(Duration::from_millis(1));
    }
    let kernel_cause = receipt
        .for_pid(pid)
        .expect("C1_NOTQUALIFIED: exact child kernel exit receipt missing");
    assert_eq!(
        kernel_cause,
        (libc::CLD_EXITED, if target.is_some() { 126 } else { 0 }),
        "C1_NOTQUALIFIED: actual child signal/exit cause mismatch"
    );
    println!(
        "C1_KERNEL_CAUSE child_pid={pid} code={} status={} nonconsuming=true",
        kernel_cause.0, kernel_cause.1
    );
    let paths = (
        lifecycle.raw().path_entered.load(Ordering::Acquire),
        lifecycle.raw().path_returned.load(Ordering::Acquire),
    );
    assert_eq!(
        paths,
        if target == Some(Stage::BeforeRead) {
            (0, 0)
        } else {
            (1, 1)
        },
        "C1_NOTQUALIFIED: incorrect actual authority path history"
    );
    if target.is_some() {
        let eof = state
            .eof
            .as_ref()
            .expect("C1_NOTQUALIFIED: no actual target transport EOF");
        let expiry = &eof.expiry;
        assert!(
            eof.clock_before.before <= eof.clock_before.after
                && eof.clock_before.after <= eof.before
                && eof.before <= eof.after
                && eof.after <= eof.clock_after.before
                && eof.clock_after.after <= returned.after
                && returned.after < dp,
            "C1_NOTQUALIFIED: early EOF brackets cross original parent deadline"
        );
        assert!(
            eof.stage == expected_stage
                && !eof.revoked
                && !eof.cancelled
                && eof.go_mask == (1u8 << expected_stage) - 2,
            "C1_NOTQUALIFIED: target GO/cancel/preceding permission chain mismatch"
        );
        assert!(
            matches!(expiry.branch, 1 | 2)
                && expiry.clock_result == 0
                && expiry.now.valid()
                && expiry.dc == dc
                && expiry.now >= dc
                && expiry.stage == u32::from(expected_stage)
                && eof.clock_after.kernel >= expiry.now,
            "C1_NOTQUALIFIED: raw successful valid same-Dc expiry branch not established"
        );
        assert!(
            lifecycle.raw().child_hold.load(Ordering::Acquire) == 0,
            "C1_NOTQUALIFIED: target permission child artificially held"
        );
        let failure = result
            .expect_err("C1_NOTQUALIFIED: target EOF unexpectedly returned usable credentials");
        assert!(
            matches!(failure.kind, FailureKind::Protocol | FailureKind::Timeout),
            "C1_NOTQUALIFIED: result is not the qualified target EOF classification"
        );
        println!("C1_EOF_OBSERVATION stage={target_stage:?} child_pid={pid} method={:?} clone3_errno={:?} eof_before_remaining_ns={} eof_after_remaining_ns={} return_remaining_ns={} raw_expiry={expiry:?} target_go=false cancelled_at_eof=false revoked_at_eof=false path_ops={paths:?} classification={:?} cleanup={:?}",
            selected.2, selected.3, dp.duration_since(eof.before).as_nanos(), dp.duration_since(eof.after).as_nanos(), dp.duration_since(returned.after).as_nanos(), failure.kind, failure.cleanup);
        positive_reap(&lifecycle, &fd, pid, dp);
        println!("C1_QUALIFIED_EARLY_EOF stage={target_stage:?} same_original_deadlines=true raw_successful_expiry=true eof_before_dp=true target_go=false credential=false");
        // All qualification, raw cause, return bounds and cleanup precede this sole target assertion.
        assert_eq!(failure.kind, FailureKind::Timeout,
            "C1_ASSERTION_RED: qualified original-child-deadline early EOF must return exact Timeout before original parent deadline");
    } else {
        let acquired = result
            .expect("C1_CONTROL_FAILURE: timely original GO with real sampling gap must acquire");
        assert!(
            acquired.cleanup == Cleanup::Reaped
                && acquired
                    .cookie
                    .as_ref()
                    .is_some_and(|c| c.as_bytes() == &COOKIE),
            "C1_CONTROL_FAILURE: synthetic credential/reap mismatch"
        );
        assert!(
            state.eof.is_none()
                && state.go_mask == 0b1110
                && probe.expiry().branch == 0
                && returned.kernel < dc,
            "C1_NOTQUALIFIED: timely control did not complete before same Dc"
        );
        positive_reap(&lifecycle, &fd, pid, dp);
        println!("C1_TIMELY_GO_CONTROL actual_sampling_gap=true original_budget=true credential_matches=true positive_reap=true");
    }
}

#[test]
#[ignore = "CC: dispatcher for isolated C1 native observation only"]
fn isolated_scenario() {
    match std::env::var("X11_CREDENTIAL_C1_CASE").as_deref() {
        Ok("before-read") => scenario(Some(Stage::BeforeRead)),
        Ok("before-frame") => scenario(Some(Stage::BeforeFrame)),
        Ok("timely-go") => scenario(None),
        Err(_) => return,
        _ => panic!("C1_FIXTURE_INFRA: unknown scenario"),
    }
    println!("C1_SCENARIO_OK");
}
#[test]
#[ignore = "CC: actual bounded K0/I1 gap and exact early EOF Timeout regression"]
fn real_early_eof_before_read_is_timeout() {
    isolation::isolated("before-read");
}
#[test]
#[ignore = "CC: same parameterized real regression at BeforeFrame"]
fn real_early_eof_before_frame_is_timeout() {
    isolation::isolated("before-frame");
}
#[test]
#[ignore = "CC: same actual sampling gap, timely original GO, credential and positive reap"]
fn real_sampling_gap_timely_go_acquires() {
    isolation::isolated("timely-go");
}
