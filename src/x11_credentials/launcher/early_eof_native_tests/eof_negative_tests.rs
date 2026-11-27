//! Two genuine EOF controls. Reuse the actual C1 sampling/probe/receipt helpers;
//! no new product hook, fabricated wait cause or external consuming waitid.
use super::super::{native, policy::Observation};
use super::*;
use std::io::Read;
use std::process::{Command, Stdio};

fn scenario(signal: bool) {
    let file = Authority::new();
    let path = file.0.join("authority");
    let lifecycle = Lifecycle::new(0, 0);
    let owner = super::super::ready_owner().expect("C1_NEG_INFRA: real owner/reaper");
    let receipt = termination::Receipt::install();
    let dp = Instant::now() + Duration::from_secs(2);
    let (gap_start, gap_release, gap_thread) = probe::gap_controller(dp);
    let probe = Probe::new(lifecycle.clone(), gap_start, gap_release);
    let tid = unsafe { libc::syscall(libc::SYS_gettid) } as i32;
    let mut captured = None;
    let mut observer = |event: Event<'_>| {
        if event.stage != Stage::BeforeRead {
            return;
        }
        assert!(captured.is_none(), "C1_NEG_INFRA: duplicate target");
        let at_stage = Pair::now();
        let (dc, prepared_dp, _) = probe.state().prepared.expect("C1_NEG_INFRA: prepared Dc");
        assert_eq!(prepared_dp, dp);
        stage_window(at_stage, dc, dp);
        let pid = lifecycle.raw().child_pid.load(Ordering::Acquire);
        let handle = owner
            .children()
            .into_iter()
            .flatten()
            .find(|(id, _)| id.pid == pid)
            .expect("C1_NEG_INFRA: canonical attached attempt")
            .1;
        let fd = event
            .pidfd
            .try_clone_to_owned()
            .expect("C1_NEG_INFRA: stable pidfd");
        // Capture the canonical owner BEFORE it can exit/reaper-retire the slot.
        assert_eq!(handle.published_pid(), Some(pid));
        if signal {
            assert_eq!(
                unsafe {
                    libc::syscall(
                        libc::SYS_pidfd_send_signal,
                        fd.as_raw_fd(),
                        libc::SIGKILL,
                        0,
                        0,
                        0,
                    )
                },
                0,
                "C1_NEG_INFRA: stable pidfd SIGKILL"
            );
        } else {
            let socket = lifecycle.raw().parent_socket.load(Ordering::Acquire);
            assert!(socket >= 0, "C1_NEG_INFRA: borrowed original parent socket");
            let bad_go = [0x5au8];
            assert_eq!(
                unsafe {
                    libc::send(
                        socket,
                        bad_go.as_ptr().cast(),
                        1,
                        libc::MSG_DONTWAIT | libc::MSG_NOSIGNAL,
                    )
                },
                1,
                "C1_NEG_INFRA: original creator sends intentionally malformed permission"
            );
        }
        // Prove actual terminal event BEFORE Dc, while creator withholds EOF
        // consumption. Poll is non-consuming; only canonical Handle can reap.
        loop {
            let pair = Pair::now();
            assert!(
                pair.after < dp && pair.kernel < dc,
                "C1_NEG_INFRA: negative child did not exit before original Dc"
            );
            if exited(&fd) && receipt.for_pid(pid).is_some() {
                break;
            }
            std::thread::sleep(Duration::from_millis(1));
        }
        let expected = if signal {
            (libc::CLD_KILLED, libc::SIGKILL)
        } else {
            (libc::CLD_EXITED, 127)
        };
        assert_eq!(
            receipt.for_pid(pid),
            Some(expected),
            "C1_NEG_INFRA: exact kernel cause"
        );
        let cause = loop {
            assert!(Instant::now() < dp, "C1_NEG_INFRA: cause deadline");
            match handle.terminal() {
                Ok(cause) => break cause,
                Err(Observation::NotReady) => std::thread::sleep(Duration::from_millis(1)),
                other => panic!("C1_NEG_INFRA: canonical terminal cause {other:?}"),
            }
        };
        let exit_before = Pair::now();
        assert!(
            exit_before.kernel < dc && exit_before.after < dp,
            "C1_NEG_INFRA: owning negative cause was not established before Dc"
        );
        assert_eq!((cause.code, cause.status), expected);
        assert_eq!(handle.observe(), Observation::Reaped);
        assert_eq!(
            handle.terminal(),
            Ok(cause),
            "C1_NEG_INFRA: retained cause after reap"
        );
        assert_eq!(
            probe.expiry().branch,
            0,
            "C1_NEG_INFRA: accidental expiry branch"
        );
        // Strong causal trap: prior127/signal is already known, but consuming
        // EOF happens AFTER the actual prepared Dc and still BEFORE original Dp.
        let consume = loop {
            let pair = Pair::now();
            assert!(
                pair.after + Duration::from_millis(100) < dp,
                "C1_NEG_INFRA: no early-EOF parent margin"
            );
            if pair.kernel.nanos() >= dc.nanos() + 20_000_000 {
                break pair;
            }
            std::thread::sleep(Duration::from_millis(1));
        };
        println!("C1_NEG_KERNEL signal={signal} pid={pid} code={} status={} before_dc={:?} dc={dc:?} consume_after_dc={:?} remaining_dp_ns={} canonical_cache=true", cause.code, cause.status, exit_before.kernel, consume.kernel, dp.duration_since(consume.after).as_nanos());
        captured = Some((
            pid,
            fd,
            handle,
            expected,
            at_stage,
            exit_before,
            consume,
            event.method,
        ));
    };
    let mut checkpoints = Checkpoints {
        mode: Mode::Auto,
        parent_observer: &mut observer,
        pause: Some(Stage::BeforeRead),
    };
    let result = policy::run(
        &mut native::Native::with_early_eof(&mut checkpoints, lifecycle.clone(), probe.clone()),
        owner,
        Request {
            authority_path: Some(&path),
            hostname: b"c1-host",
            display_number: "100001",
        },
        dp,
    );
    let returned = Pair::now();
    assert!(
        returned.after < dp,
        "C1_NEG_INFRA: return at/after original Dp"
    );
    // Join only an already-finished observation controller, never a product wait.
    assert!(
        gap_thread.is_finished(),
        "C1_NEG_INFRA: gap controller unfinished"
    );
    gap_thread
        .join()
        .expect("C1_NEG_INFRA: gap controller panic");
    let state = probe.state();
    let dc = sampling(&state, dp);
    let (pid, fd, handle, expected, at_stage, exit_before, consume, method) =
        captured.expect("C1_NEG_INFRA: target marker missing");
    stage_window(at_stage, dc, dp);
    assert_eq!(lifecycle.raw().creator_tid.load(Ordering::Acquire), tid);
    assert!(
        state
            .attempts
            .iter()
            .any(|a| a.result == Some(pid as isize) && a.method == method),
        "C1_NEG_INFRA: attempt identity"
    );
    let eof = state
        .eof
        .expect("C1_NEG_INFRA: actual transport EOF missing");
    assert!(
        eof.clock_before.before <= eof.clock_before.after
            && eof.clock_before.after <= eof.before
            && eof.before <= eof.after
            && eof.after <= eof.clock_after.before
            && eof.clock_after.after <= returned.after
            && eof.clock_before.kernel >= consume.kernel
            && consume.kernel >= dc
            && exit_before.kernel < dc
            && returned.after < dp,
        "C1_NEG_INFRA: actual late-child/early-parent EOF brackets"
    );
    assert!(
        eof.stage == 2
            && eof.go_mask == 0b10
            && !eof.cancelled
            && !eof.revoked
            && eof.expiry.branch == 0
            && probe.expiry().branch == 0,
        "C1_NEG_INFRA: expiry/cancel/GO history"
    );
    assert_eq!(lifecycle.raw().child_hold.load(Ordering::Acquire), 0);
    assert_eq!(
        (
            lifecycle.raw().path_entered.load(Ordering::Acquire),
            lifecycle.raw().path_returned.load(Ordering::Acquire)
        ),
        (0, 0)
    );
    let cached = handle.terminal().expect("C1_NEG_INFRA: lost owning cause");
    assert_eq!((cached.code, cached.status), expected);
    positive_reap(&lifecycle, &fd, pid, dp);
    let failure = result.expect_err("C1_NEG_ASSERTION: negative EOF must never issue credentials");
    println!("C1_NEG_QUALIFIED signal={signal} actual_eof=true prior_cause={expected:?} eof_after_dc=true return_before_dp=true positive_reap=1 kind={:?} cleanup={:?}", failure.kind, failure.cleanup);
    assert_eq!(failure.kind, FailureKind::Protocol,
        "C1_NEG_ASSERTION: genuine generic127/signal EOF remains exact Protocol, never Timeout after Dc before Dp");
}

#[test]
#[ignore = "CC: dispatcher for two isolated genuine negative EOF controls"]
fn isolated_negative() {
    match std::env::var("X11_CREDENTIAL_C1_NEGATIVE").as_deref() {
        Ok("bad-go") => scenario(false),
        Ok("signal") => scenario(true),
        Err(_) => return,
        _ => panic!("C1_NEG_INFRA: unknown control"),
    }
    println!("C1_NEG_SCENARIO_OK");
}
#[test]
#[ignore = "CC: actual badGO127 before Dc, actual EOF after Dc before Dp"]
fn real_generic127_eof_after_dc_is_protocol() {
    isolated("bad-go");
}
#[test]
#[ignore = "CC: stable-pidfd SIGKILL before Dc, actual EOF after Dc before Dp"]
fn real_signal_eof_after_dc_is_protocol() {
    isolated("signal");
}

// Existing C1 isolation dispatcher is intentionally byte-protected. This small
// local bounded runner mounts only the new negative dispatcher; fixtures above
// reuse the existing actual C1 helpers without changing their bodies.
fn isolated(case: &str) {
    let mut child = Command::new(std::env::current_exe().unwrap())
        .args(["--exact", "x11_credentials::launcher::early_eof_native_tests::eof_negative_tests::isolated_negative",
            "--ignored", "--nocapture", "--test-threads=1"])
        .env("X11_CREDENTIAL_C1_NEGATIVE", case)
        .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped())
        .spawn().expect("C1_NEG_INFRA: owned subprocess");
    let mut stdout = child.stdout.take().unwrap();
    let mut stderr = child.stderr.take().unwrap();
    for fd in [stdout.as_raw_fd(), stderr.as_raw_fd()] {
        let flags = unsafe { libc::fcntl(fd, libc::F_GETFL) };
        assert!(
            flags >= 0 && unsafe { libc::fcntl(fd, libc::F_SETFL, flags | libc::O_NONBLOCK) } == 0
        );
    }
    let until = Instant::now() + Duration::from_secs(8); // Containment, not Dp.
    let mut out = Vec::new();
    let mut err = Vec::new();
    let status = loop {
        drain(&mut stdout, &mut out);
        drain(&mut stderr, &mut err);
        if let Some(status) = child.try_wait().expect("C1_NEG_INFRA: subprocess status") {
            break status;
        }
        if Instant::now() >= until {
            let _ = child.kill();
            let cleanup = Instant::now() + Duration::from_millis(200);
            while Instant::now() < cleanup && child.try_wait().ok().flatten().is_none() {
                std::thread::sleep(Duration::from_millis(2));
            }
            panic!("C1_NEG_INFRA: subprocess containment exceeded");
        }
        std::thread::sleep(Duration::from_millis(2));
    };
    drain(&mut stdout, &mut out);
    drain(&mut stderr, &mut err);
    assert!(!out.windows(16).any(|b| b == COOKIE) && !err.windows(16).any(|b| b == COOKIE));
    let out = String::from_utf8_lossy(&out);
    let err = String::from_utf8_lossy(&err);
    println!("C1_NEG_SUBPROCESS case={case} status={status}\n{out}\n{err}");
    assert!(
        status.success() && out.contains("C1_NEG_SCENARIO_OK"),
        "C1_NEG_SUBPROCESS_FAILED: inspect actual cause/EOF qualifications"
    );
}
fn drain(reader: &mut impl Read, output: &mut Vec<u8>) {
    let mut bytes = [0u8; 4096];
    for _ in 0..16 {
        match reader.read(&mut bytes) {
            Ok(0) => break,
            Ok(n) => {
                assert!(output.len() + n <= 65536, "C1_NEG_INFRA: noisy output");
                output.extend_from_slice(&bytes[..n]);
            }
            Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => break,
            Err(e) if e.kind() == std::io::ErrorKind::Interrupted => continue,
            Err(e) => panic!("C1_NEG_INFRA: output {e}"),
        }
    }
}
