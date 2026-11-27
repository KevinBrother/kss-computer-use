//! Parent-only nonblocking private transport. Every retry shares one deadline;
//! no read, write, poll or completion wait uses a fresh budget.
use crate::x11_credentials::{
    ipc::{AuthorityRead, ReplyGate},
    FailureKind,
};
use std::io::{Read, Write};
use std::os::fd::AsRawFd;
use std::os::unix::net::UnixStream;
use std::time::Instant;

/// EOF provenance survives until the owning attempt's cause is considered.
/// Ordinary I/O, wrong markers and frame/parse failures are never EOF evidence.
#[derive(Debug)]
pub(super) enum Error {
    Failure(FailureKind),
    Eof(FailureKind),
}
impl From<FailureKind> for Error {
    fn from(kind: FailureKind) -> Self {
        Self::Failure(kind)
    }
}
pub(super) enum ReadOutcome {
    Data(usize),
    Eof,
}

pub(super) fn live(deadline: Instant) -> Result<(), FailureKind> {
    if Instant::now() >= deadline {
        Err(FailureKind::Timeout)
    } else {
        Ok(())
    }
}
fn ready(socket: &UnixStream, events: i16, deadline: Instant) -> Result<(), FailureKind> {
    loop {
        live(deadline)?;
        let mut poll = libc::pollfd {
            fd: socket.as_raw_fd(),
            events,
            revents: 0,
        };
        // Floor, not ceil: the absolute deadline is checked again on every turn.
        let millis = deadline
            .saturating_duration_since(Instant::now())
            .as_millis()
            .min(25) as i32;
        let result = unsafe { libc::poll(&mut poll, 1, millis) };
        live(deadline)?;
        if result < 0 {
            if std::io::Error::last_os_error().kind() == std::io::ErrorKind::Interrupted {
                continue;
            }
            return Err(FailureKind::ReadFailed);
        }
        if poll.revents & libc::POLLNVAL != 0 {
            return Err(FailureKind::ReadFailed);
        }
        if result > 0 {
            return Ok(());
        }
    }
}
pub(super) fn read(
    socket: &mut UnixStream,
    bytes: &mut [u8],
    deadline: Instant,
    #[cfg(test)] probe: Option<
        &crate::x11_credentials::launcher::early_eof_native_tests::probe::Probe,
    >,
) -> Result<ReadOutcome, FailureKind> {
    loop {
        live(deadline)?;
        #[cfg(test)]
        let clock = probe
            .map(|_| crate::x11_credentials::launcher::early_eof_native_tests::probe::Pair::now());
        #[cfg(test)]
        let before = probe.map(|_| Instant::now());
        match socket.read(bytes) {
            Ok(n) => {
                #[cfg(test)]
                if n == 0 {
                    if let Some(probe) = probe {
                        probe.eof(before.unwrap(), Instant::now(), clock.unwrap());
                    }
                }
                live(deadline)?;
                return Ok(if n == 0 {
                    ReadOutcome::Eof
                } else {
                    ReadOutcome::Data(n)
                });
            }
            Err(e) if e.kind() == std::io::ErrorKind::Interrupted => continue,
            Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => {
                ready(socket, libc::POLLIN, deadline)?
            }
            Err(_) => return Err(FailureKind::ReadFailed),
        }
    }
}
pub(super) fn byte(socket: &mut UnixStream, expected: u8, deadline: Instant) -> Result<(), Error> {
    let mut byte = [0];
    match read(
        socket,
        &mut byte,
        deadline,
        #[cfg(test)]
        None,
    )? {
        ReadOutcome::Eof => Err(Error::Eof(FailureKind::ChildSetupFailed)),
        ReadOutcome::Data(1) if byte[0] == expected => Ok(()),
        ReadOutcome::Data(_) => Err(Error::Failure(FailureKind::ChildSetupFailed)),
    }
}
pub(super) enum WritePoint {
    Before,
    After,
}
pub(super) fn allow(
    socket: &mut UnixStream,
    deadline: Instant,
    mut observe: impl FnMut(WritePoint),
) -> Result<(), FailureKind> {
    loop {
        live(deadline)?;
        observe(WritePoint::Before);
        match socket.write(&[0xa5]) {
            Ok(1) => {
                observe(WritePoint::After);
                return live(deadline);
            }
            Ok(_) => return Err(FailureKind::ReadFailed),
            Err(e) if e.kind() == std::io::ErrorKind::Interrupted => continue,
            Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => {
                ready(socket, libc::POLLOUT, deadline)?
            }
            Err(_) => return Err(FailureKind::ReadFailed),
        }
    }
}
pub(super) fn receive(socket: &mut UnixStream, deadline: Instant) -> Result<AuthorityRead, Error> {
    let mut gate = ReplyGate::new(deadline);
    let mut bytes = [0u8; 8192];
    let mut received_any = false;
    loop {
        let read = read(
            socket,
            &mut bytes,
            deadline,
            #[cfg(test)]
            None,
        );
        match read {
            Ok(ReadOutcome::Eof) => {
                // Complete frames (including their error statuses) retain the
                // original finish path. Partial frames retain IncompleteReply;
                // an earlier ingest error already returned immediately below.
                let result = gate.finish(Instant::now());
                return match result {
                    Err(FailureKind::IncompleteReply) if !received_any => {
                        Err(Error::Eof(FailureKind::IncompleteReply))
                    }
                    other => other.map_err(Error::Failure),
                };
            }
            Ok(ReadOutcome::Data(n)) => {
                received_any = true;
                let result = gate.ingest(&bytes[..n], Instant::now());
                bytes.fill(0);
                result?;
            }
            Err(error) => {
                bytes.fill(0);
                return Err(error.into());
            }
        }
    }
}
