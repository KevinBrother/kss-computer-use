//! Real linked libxcb + actual production sender over OWNED bounded socket pairs.
//! Not a live X server/input/GUI acceptance claim; no credentials or DISPLAY.
use super::super::{read_marker, Marker};
use super::*;
use std::io::{ErrorKind, Read, Write};
use std::net::Shutdown;
use std::os::unix::net::UnixStream;
use std::sync::{mpsc, Mutex};
use std::time::Duration;
use xcb::{x, Cookie, XidNew};

static SERIAL: Mutex<()> = Mutex::new(());
const MAJOR: u8 = 131;
const PROPERTY: u32 = 0xa1b2_c3d4;
const DEVICE: u16 = 0x2345;
#[derive(Clone, Copy)]
enum Mode {
    Reply,
    FirstError,
    Missing,
    Drop,
}
#[derive(Default)]
struct Seen {
    lookups: usize,
    requests: Vec<Vec<u8>>,
}
fn word(b: &[u8], at: usize) -> u16 {
    u16::from_ne_bytes(b[at..at + 2].try_into().unwrap())
}
fn put16(b: &mut [u8], at: usize, value: u16) {
    b[at..at + 2].copy_from_slice(&value.to_ne_bytes());
}
fn put32(b: &mut [u8], at: usize, value: u32) {
    b[at..at + 4].copy_from_slice(&value.to_ne_bytes());
}
fn peer(mut stream: UnixStream, mode: Mode) -> Seen {
    stream
        .set_read_timeout(Some(Duration::from_secs(2)))
        .unwrap();
    stream
        .set_write_timeout(Some(Duration::from_secs(2)))
        .unwrap();
    let mut hello = [0; 12];
    stream.read_exact(&mut hello).unwrap();
    assert_eq!(
        hello[0],
        if cfg!(target_endian = "little") {
            b'l'
        } else {
            b'B'
        }
    );
    assert_eq!(word(&hello, 2), 11);
    assert_eq!((word(&hello, 6), word(&hello, 8)), (0, 0));
    let mut setup = [0; 40];
    setup[0] = 1;
    put16(&mut setup, 2, 11);
    put16(&mut setup, 6, 8);
    put32(&mut setup, 12, 0x0200_0000);
    put32(&mut setup, 16, 0x001f_ffff);
    put16(&mut setup, 26, u16::MAX);
    setup[32..36].copy_from_slice(&[32, 32, 8, 255]);
    stream.write_all(&setup).unwrap();
    let mut seen = Seen::default();
    for sequence in 1..=8 {
        let mut header = [0; 4];
        match stream.read_exact(&mut header) {
            Err(e) if e.kind() == ErrorKind::UnexpectedEof => return seen,
            value => value.unwrap(),
        }
        let size = usize::from(word(&header, 2)) * 4;
        assert!((4..=128).contains(&size));
        let mut packet = vec![0; size];
        packet[..4].copy_from_slice(&header);
        stream.read_exact(&mut packet[4..]).unwrap();
        if header[0] == 98 {
            // Actual libxcb resolves the named extension; opcode is not injected.
            assert!(packet.len() >= 8);
            let size = usize::from(word(&packet, 4));
            assert!(size <= packet.len() - 8);
            assert_eq!(&packet[8..8 + size], b"XInputExtension");
            seen.lookups += 1;
            let mut reply = [0; 32];
            reply[0] = 1;
            put16(&mut reply, 2, sequence);
            reply[8..10].copy_from_slice(&[1, MAJOR]);
            stream.write_all(&reply).unwrap();
            continue;
        }
        assert_eq!((header[0], header[1], size), (MAJOR, 59, 24));
        assert_eq!(word(&packet, 2), 6);
        assert_eq!(word(&packet, 4), DEVICE);
        assert_eq!(&packet[6..8], &[0, 0]);
        assert_eq!(&packet[8..12], &PROPERTY.to_ne_bytes());
        assert_eq!(&packet[12..20], &[0; 8]);
        assert_eq!(&packet[20..24], &1u32.to_ne_bytes());
        seen.requests.push(packet);
        if matches!(mode, Mode::Drop) {
            stream.shutdown(Shutdown::Both).unwrap();
            return seen;
        }
        if matches!(mode, Mode::FirstError) && seen.requests.len() == 1 {
            let mut error = [0; 32];
            error[1] = 2; // BadValue, checked reply request's actual sequence.
            put16(&mut error, 2, sequence);
            put16(&mut error, 8, 59);
            error[10] = MAJOR;
            stream.write_all(&error).unwrap();
        } else if matches!(mode, Mode::Missing) {
            let mut reply = [0; 32]; // typeNone/format0 must stay Missing.
            reply[0] = 1;
            put16(&mut reply, 2, sequence);
            stream.write_all(&reply).unwrap();
        } else {
            let mut reply = [0; 36];
            reply[0] = 1;
            put16(&mut reply, 2, sequence);
            put32(&mut reply, 4, 1);
            put32(&mut reply, 8, 19); // INTEGER, not property atom identity.
            put32(&mut reply, 16, 1);
            reply[20] = 8;
            reply[32] = 1;
            stream.write_all(&reply).unwrap();
        }
    }
    panic!("owned marker peer request bound exhausted");
}
fn capture(mode: Mode, body: impl FnOnce(&Connection)) -> Seen {
    let _serial = SERIAL.lock().unwrap();
    let (client, server) = UnixStream::pair().unwrap();
    // Absolute watchdog closes BOTH sockets, including a stalled C reply wait.
    // IO deadlines alone on the peer would not bound a blocked libxcb client.
    let stop_client = client.try_clone().unwrap();
    let stop_server = server.try_clone().unwrap();
    let close = client.try_clone().unwrap();
    let (finished, done) = mpsc::channel();
    let watchdog = std::thread::spawn(move || {
        let timely = done.recv_timeout(Duration::from_secs(6)).is_ok();
        let _ = stop_client.shutdown(Shutdown::Both);
        let _ = stop_server.shutdown(Shutdown::Both);
        timely
    });
    let worker = std::thread::spawn(move || peer(server, mode));
    let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
        let connection = Connection::connect_with_fd(client.into(), None).unwrap();
        body(&connection);
    }));
    let _ = close.shutdown(Shutdown::Both);
    let _ = finished.send(());
    let timely = watchdog.join().unwrap();
    let seen = worker.join(); // socket shutdown + bounded8 requests bounds this.
    if let Err(panic) = result {
        std::panic::resume_unwind(panic);
    }
    assert!(timely, "owned marker peer absolute watchdog expired");
    seen.unwrap()
}
fn property() -> x::Atom {
    x::Atom::new(PROPERTY)
}
fn marked(connection: &Connection) {
    assert_eq!(
        read_marker(connection, i32::from(DEVICE), property()),
        Marker::Reply {
            actual_type: 19,
            format: 8,
            items: 1,
            bytes_after: 0,
            first_byte: Some(1),
        }
    );
}
#[test]
fn marker_actual_sender_extension_header_device_typed_reply_and_reuse() {
    let seen = capture(Mode::Reply, |connection| {
        marked(connection);
        marked(connection);
    });
    assert_eq!((seen.lookups, seen.requests.len()), (1, 2));
}
#[test]
fn marker_checked_protocol_error_is_unreadable_and_same_connection_reuses() {
    let seen = capture(Mode::FirstError, |connection| {
        assert_eq!(
            read_marker(connection, i32::from(DEVICE), property()),
            Marker::Unreadable
        );
        connection.has_error().unwrap();
        marked(connection);
    });
    assert_eq!((seen.lookups, seen.requests.len()), (1, 2));
}
#[test]
fn marker_missing_property_avoids_zero_format_enum() {
    let seen = capture(Mode::Missing, |connection| {
        assert_eq!(
            read_marker(connection, i32::from(DEVICE), property()),
            Marker::Missing
        );
    });
    assert_eq!(seen.requests.len(), 1);
}
#[test]
fn marker_transport_loss_then_zero_sequence_are_unreadable_without_wait_zero() {
    let seen = capture(Mode::Drop, |connection| {
        assert_eq!(
            read_marker(connection, i32::from(DEVICE), property()),
            Marker::Unreadable
        );
        assert!(connection.has_error().is_err());
        let request = MarkerRequest::new(DEVICE, PROPERTY).unwrap();
        assert_eq!(connection.send_request(&request).sequence(), 0);
        assert_eq!(
            read_marker(connection, i32::from(DEVICE), property()),
            Marker::Unreadable
        );
    });
    assert_eq!(seen.requests.len(), 1);
}
#[test]
fn marker_descriptor_contention_returns_zero_and_unreadable_then_reuses() {
    let seen = capture(Mode::Reply, |connection| {
        let guard = EXTENSION.lock().unwrap();
        let request = MarkerRequest::new(DEVICE, PROPERTY).unwrap();
        assert_eq!(connection.send_request(&request).sequence(), 0);
        assert_eq!(
            read_marker(connection, i32::from(DEVICE), property()),
            Marker::Unreadable
        );
        drop(guard);
        marked(connection);
    });
    assert_eq!(seen.requests.len(), 1);
}
#[test]
fn marker_poisoned_descriptor_fails_closed_before_any_send() {
    let seen = capture(Mode::Reply, |connection| {
        let isolated = Mutex::new(Extension::new());
        let _ = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            let _guard = isolated.lock().unwrap();
            panic!("intentional local test-lock poison; no product descriptor poisoned");
        }));
        assert!(isolated.is_poisoned());
        let request = MarkerRequest::new(DEVICE, PROPERTY).unwrap();
        assert_eq!(request.send_locked(connection, true, &isolated), 0);
        marked(connection);
    });
    assert_eq!(seen.requests.len(), 1);
}
