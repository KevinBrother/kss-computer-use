//! Disposable process only; never shares global reaper state with other cases.
use std::io::Read;
use std::os::fd::AsRawFd;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

pub(super) fn isolated(case: &str) {
    let mut host = Command::new(std::env::current_exe().unwrap())
        .args([
            "--exact",
            "x11_credentials::launcher::early_eof_native_tests::isolated_scenario",
            "--ignored",
            "--nocapture",
            "--test-threads=1",
        ])
        .env("X11_CREDENTIAL_C1_CASE", case)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .expect("C1_FIXTURE_INFRA: owned subprocess");
    let mut out = host.stdout.take().unwrap();
    let mut err = host.stderr.take().unwrap();
    for fd in [out.as_raw_fd(), err.as_raw_fd()] {
        let flags = unsafe { libc::fcntl(fd, libc::F_GETFL) };
        assert!(
            flags >= 0 && unsafe { libc::fcntl(fd, libc::F_SETFL, flags | libc::O_NONBLOCK) } == 0,
            "C1_FIXTURE_INFRA: nonblocking subprocess output"
        );
    }
    let until = Instant::now() + Duration::from_secs(8); // Containment only, not a product budget.
    let mut stdout = Vec::new();
    let mut stderr = Vec::new();
    let status = loop {
        drain(&mut out, &mut stdout);
        drain(&mut err, &mut stderr);
        if let Some(status) = host.try_wait().expect("C1_FIXTURE_INFRA: host status") {
            break status;
        }
        if Instant::now() >= until {
            let _ = host.kill();
            let cleanup = Instant::now() + Duration::from_millis(200);
            while Instant::now() < cleanup && host.try_wait().ok().flatten().is_none() {
                std::thread::sleep(Duration::from_millis(2));
            }
            panic!("C1_FIXTURE_INFRA: owned subprocess exceeded8s; no target RED");
        }
        std::thread::sleep(Duration::from_millis(2));
    };
    drain(&mut out, &mut stdout);
    drain(&mut err, &mut stderr);
    assert!(
        !stdout.windows(16).any(|b| b == super::COOKIE)
            && !stderr.windows(16).any(|b| b == super::COOKIE),
        "C1_FIXTURE_INFRA: credential output"
    );
    let out = String::from_utf8_lossy(&stdout);
    let err = String::from_utf8_lossy(&stderr);
    // Replay once on both success and failure so per-case qualification is visible.
    println!("C1_SUBPROCESS case={case} status={status}\n{out}\n{err}");
    assert!(
        status.success(),
        "C1_SUBPROCESS_FAILED case={case}; inspect qualification and exact inner assertion"
    );
    assert!(
        out.contains("C1_SCENARIO_OK"),
        "C1_FIXTURE_INFRA: success marker absent"
    );
}
fn drain(reader: &mut impl Read, output: &mut Vec<u8>) {
    let mut bytes = [0u8; 4096];
    for _ in 0..16 {
        match reader.read(&mut bytes) {
            Ok(0) => break,
            Ok(n) => {
                assert!(
                    output.len() + n <= 65536,
                    "C1_FIXTURE_INFRA: noisy subprocess"
                );
                output.extend_from_slice(&bytes[..n]);
            }
            Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => break,
            Err(e) if e.kind() == std::io::ErrorKind::Interrupted => continue,
            Err(e) => panic!("C1_FIXTURE_INFRA: output {e}"),
        }
    }
}
