//! Fixed, read-only XIGetProperty sender on the EXISTING scoped XCB borrow.
//! xcb1.7.1 Device::serialize stores u16 through an alignment1 byte buffer.
//! Bypass only that request encoder, not its checked cookie/reply or authority.
use std::ffi::{c_char, c_int, c_void};
use std::sync::Mutex;
use xcb::{ffi::xcb_connection_t, xinput, Connection};

const PARTS: usize = 2;
const MINOR_OPCODE: u8 = 59;
const CHECKED: c_int = 1;

#[repr(C)]
struct Extension {
    name: *const c_char,
    global_id: c_int,
}
impl Extension {
    const fn new() -> Self {
        Self {
            name: b"XInputExtension\0".as_ptr().cast(),
            global_id: 0,
        }
    }
}
// SAFETY: name points only to immutable process-lifetime NUL bytes. The sole
// production instance lives at a stable static Mutex address. No references or
// pointers escape this module; C alone updates global_id, ONLY during send while
// this mutex is held. A guard is never retained through a reply wait. The C ABI
// is public xcb/xcbext.h, identical to xcb1.7.1's private FFI representation.
unsafe impl Send for Extension {}
static EXTENSION: Mutex<Extension> = Mutex::new(Extension::new());

#[repr(C)]
struct ProtocolRequest {
    count: usize,
    ext: *mut Extension,
    opcode: u8,
    isvoid: u8,
}
#[derive(Clone, Copy)]
#[repr(C)]
struct IoVec {
    base: *mut c_void,
    len: usize,
}
#[repr(C, align(4))]
struct AlignedBytes([u8; 24]);

#[link(name = "xcb")]
extern "C" {
    // PUBLIC libxcb ABI; Rust xcb's equivalent declaration/types are pub(crate).
    // vector[-2..0] must exist, hence four slots and pointer to slot2 below.
    fn xcb_send_request64(
        connection: *mut xcb_connection_t,
        flags: c_int,
        vector: *mut IoVec,
        request: *const ProtocolRequest,
    ) -> u64;
}

pub(super) struct MarkerRequest {
    device: u16,
    property: u32,
}
impl MarkerRequest {
    pub(super) fn new(device: u16, property: u32) -> Option<Self> {
        (device != 0 && property != 0).then_some(Self { device, property })
    }

    /// Alignment-independent pure encoder, used by the REAL sender below.
    /// Header is filled by libxcb from its normal extension descriptor; all
    /// fields match XML XIGetProperty: readonly/ANY/offset0/length1, 24 bytes.
    fn encode(&self, output: &mut [u8]) -> bool {
        if output.len() != 24 {
            return false;
        }
        output.fill(0);
        output[4..6].copy_from_slice(&self.device.to_ne_bytes());
        output[8..12].copy_from_slice(&self.property.to_ne_bytes());
        output[20..24].copy_from_slice(&1u32.to_ne_bytes());
        true
    }

    fn send_locked(
        &self,
        connection: &Connection,
        checked: bool,
        extension: &Mutex<Extension>,
    ) -> u64 {
        let mut bytes = AlignedBytes([0; 24]);
        if !self.encode(&mut bytes.0) {
            return 0;
        }
        let Ok(mut extension) = extension.try_lock() else {
            return 0;
        };
        let protocol = ProtocolRequest {
            count: PARTS,
            ext: &mut *extension,
            opcode: MINOR_OPCODE,
            isvoid: 0,
        };
        let mut parts = [IoVec {
            base: std::ptr::null_mut(),
            len: 0,
        }; 4];
        parts[2] = IoVec {
            base: bytes.0.as_mut_ptr().cast(),
            len: 24,
        };
        //24 is already padded to4; slot3 is zero length. Slots0/1 are writable.
        // SAFETY: live aligned scratch, stable locked extension, repr(C) public
        // ABI, valid live scoped connection. libxcb consumes/copies iovecs before
        // return; no payload pointer is retained. No raw flag, fd or extra IO.
        // Guard drops at this return, BEFORE the caller can wait_for_reply.
        unsafe {
            xcb_send_request64(
                connection.get_raw_conn(),
                if checked { CHECKED } else { 0 },
                parts.as_mut_ptr().add(2),
                &protocol,
            )
        }
    }
}

// SAFETY: exact fixed XIGetProperty layout/opcode/reply expectation. The returned
// sequence belongs to THIS connection/request; checked flag is passed unchanged.
// Sequence0 is send failure and must be rejected before wait (read_marker does).
unsafe impl xcb::RawRequest for MarkerRequest {
    fn raw_request(&self, connection: &Connection, checked: bool) -> u64 {
        self.send_locked(connection, checked, &EXTENSION)
    }
}
impl xcb::Request for MarkerRequest {
    type Cookie = xinput::XiGetPropertyCookie;
    const IS_VOID: bool = false;
}
impl xcb::RequestWithReply for MarkerRequest {
    type Reply = xinput::XiGetPropertyReply;
    type Cookie = xinput::XiGetPropertyCookie;
    type CookieUnchecked = xinput::XiGetPropertyCookieUnchecked;
}

#[cfg(test)]
#[path = "codec_tests.rs"]
mod codec_tests;
#[cfg(test)]
#[path = "wire_tests.rs"]
mod wire_tests;
