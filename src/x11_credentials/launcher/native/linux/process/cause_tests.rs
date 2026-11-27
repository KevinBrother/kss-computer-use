//! Supplemental cache/lock tests only; genuine EOF evidence lives in the
//! isolated negative controls and the unchanged parameterized C1 regression.
use super::*;
use std::os::fd::IntoRawFd;
use std::os::unix::net::UnixStream;

fn published() -> (Arc<Process>, UnixStream) {
    let (fd, peer) = UnixStream::pair().unwrap();
    let process = Arc::new(Process::new(None));
    unsafe {
        process.output_pointer().write(fd.into_raw_fd());
    }
    process.result.store(12345, Ordering::Release);
    (process, peer)
}

#[test]
fn shared_owner_returns_cached_cause_after_reaped_without_second_wait() {
    let (process, _peer) = published();
    let reaper = process.clone();
    let cause = TerminalCause {
        code: libc::CLD_EXITED,
        status: 126,
    };
    {
        let mut state = reaper.reaped.lock().unwrap();
        state.cause = Some(cause);
        state.reaped = true;
    }
    // This is a socket, not a pidfd: a fresh waitid would fail. Both observers
    // must use the same retained positive evidence, not reacquire kernel status.
    assert_eq!(process.observe(), Observation::Reaped);
    assert_eq!(process.terminal(), Ok(cause));
    assert_eq!(reaper.terminal(), Ok(cause));
    assert!(cause.is_expiry());
}

#[test]
fn generic_signal_unknown_and_busy_cannot_be_known_expiry() {
    for cause in [
        TerminalCause {
            code: libc::CLD_EXITED,
            status: 127,
        },
        TerminalCause {
            code: libc::CLD_KILLED,
            status: libc::SIGKILL,
        },
        TerminalCause {
            code: libc::CLD_KILLED,
            status: 126,
        },
        TerminalCause {
            code: libc::CLD_EXITED,
            status: 0,
        },
    ] {
        assert!(!cause.is_expiry());
    }
    let unpublished = Process::new(None);
    assert_eq!(unpublished.terminal(), Err(Observation::Failed));
    let (process, _peer) = published();
    {
        let _busy = process.reaped.lock().unwrap();
        assert_eq!(process.terminal(), Err(Observation::NotReady));
    }
    assert_eq!(process.terminal(), Err(Observation::Failed));
    assert!(!process.reaped.lock().unwrap().reaped);
    assert!(process.reaped.lock().unwrap().cause.is_none());
}

#[test]
fn frame_eof_provenance_preserves_complete_partial_and_malformed_replies() {
    use super::super::transport::{self, Error};
    use crate::x11_credentials::{ipc::AuthorityRead, FailureKind};
    use std::io::Write;
    use std::time::{Duration, Instant};

    fn receive(bytes: &[u8]) -> Result<AuthorityRead, Error> {
        let (mut parent, mut child) = UnixStream::pair().unwrap();
        parent.set_nonblocking(true).unwrap();
        child.write_all(bytes).unwrap();
        child.shutdown(std::net::Shutdown::Write).unwrap();
        transport::receive(&mut parent, Instant::now() + Duration::from_secs(1))
    }
    assert!(matches!(
        receive(&[]),
        Err(Error::Eof(FailureKind::IncompleteReply))
    ));
    assert!(matches!(
        receive(b"XAC"),
        Err(Error::Failure(FailureKind::IncompleteReply))
    ));
    assert!(matches!(
        receive(b"BAD!\x01\0\0\0\0\0\0\0"),
        Err(Error::Failure(FailureKind::Protocol))
    ));
    // Complete success and error-status frames still go through ReplyGate.finish.
    assert!(matches!(receive(b"XACR\x01\0\0\0\0\0\0\0"),
        Ok(AuthorityRead::Bytes(bytes)) if bytes.is_empty()));
    assert!(matches!(
        receive(b"XACR\x01\x02\0\0\0\0\0\0"),
        Err(Error::Failure(FailureKind::ReadFailed))
    ));
}
