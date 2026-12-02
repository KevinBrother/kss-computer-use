//! macOS platform primitives for [`super::DesktopBackend`].
//!
//! - Capture: in-memory via the `screenshots` crate, which uses the
//!   CoreGraphics `CGDisplay::screenshot` API (CGWindowListCreateImage) —
//!   no subprocess, no temporary files. The actual encoded PNG dimensions
//!   are authoritative for `Capture.width/height`. `CGDisplayPixelsWide/High`
//!   is used only as a sanity cross-check when it is at least as large as the
//!   capture: some logical display modes (e.g. scaled "more space" modes)
//!   make `CGDisplayPixelsWide` report the logical-mode size, which is
//!   SMALLER than the backing store `CGDisplay::screenshot` actually
//!   renders; a valid capture must never be rejected for that.
//! - Permissions: `CGPreflightScreenCaptureAccess` preflight before capture
//!   (macOS 10.15+ FFI, no prompt; the CG API would otherwise return a
//!   wallpaper-only or null image). Input permission is preflighted via
//!   `AXIsProcessTrusted` — also never prompting — in `create_enigo`.

use super::capture::{encode_png, ScreenCaptureError, TargetScreen};
use super::BackendError;

// ---------------------------------------------------------------------------
// FFI (no extra crate dependencies; linked frameworks are always present).
// ---------------------------------------------------------------------------

use std::ffi::{c_char, c_void, CStr};

type CGDirectDisplayID = u32;

#[link(name = "CoreGraphics", kind = "framework")]
extern "C" {
    /// Pixel width/height reported by CoreGraphics for a display. Note: this
    /// reflects the current display MODE and may be a logical-mode size
    /// smaller than the actual backing store rendered by
    /// `CGDisplay::screenshot`; use only as a >= cross-check.
    fn CGDisplayPixelsWide(display: CGDirectDisplayID) -> usize;
    fn CGDisplayPixelsHigh(display: CGDirectDisplayID) -> usize;
    /// Screen Recording permission preflight (macOS 10.15+). Never prompts.
    fn CGPreflightScreenCaptureAccess() -> bool;
}

#[link(name = "CoreFoundation", kind = "framework")]
extern "C" {
    fn CFDictionaryGetValue(dict: *const c_void, key: *const c_void) -> *const c_void;
    fn CFStringCreateWithCString(
        alloc: *const c_void,
        cstr: *const c_char,
        encoding: u32,
    ) -> *const c_void;
    fn CFBooleanGetValue(b: *const c_void) -> bool;
    fn CFRelease(cf: *const c_void);
}

#[link(name = "CoreGraphics", kind = "framework")]
extern "C" {
    /// Login-session dictionary (owned by the caller; CFRelease it).
    fn CGSessionCopyCurrentDictionary() -> *const c_void;
    fn CGDisplayIsAsleep(display: CGDirectDisplayID) -> bool;
}

#[link(name = "ApplicationServices", kind = "framework")]
extern "C" {
    // HIServices: OSErr GetFrontProcess(ProcessSerialNumber *).
    fn GetFrontProcess(psn: *mut ProcessSerialNumber) -> i16;
    /// Accessibility (input injection) permission preflight. Never prompts.
    fn AXIsProcessTrusted() -> bool;
}

// ---------------------------------------------------------------------------
// Backend hooks
// ---------------------------------------------------------------------------

#[repr(C)]
#[derive(Default)]
struct ProcessSerialNumber {
    high: u32,
    low: u32,
}

/// Read the front application instance without looking at its windows, fields,
/// text or selection. A PSN identifies one launch, not a focused widget.
pub(super) fn foreground_identity() -> Option<super::ForegroundIdentity> {
    let mut psn = ProcessSerialNumber::default();
    // SAFETY: the SDK writes two UInt32s to this caller-owned output record.
    if unsafe { GetFrontProcess(&mut psn) } != 0 {
        return None;
    }
    super::ForegroundIdentity::new((u64::from(psn.high) << 32) | u64::from(psn.low))
}

/// No thread-level preparation needed on macOS (input units == global
/// CoreGraphics points, independent of any process DPI declaration).
pub(crate) fn prepare_thread() -> Result<(), BackendError> {
    Ok(())
}

/// Create the raw input driver. macOS requires the Accessibility grant; this
/// preflights WITHOUT prompting and refuses to construct otherwise, so
/// `DesktopBackend::new()` never silently claims input capability it lacks.
/// The driver itself comes from `rpa_native_input::native_driver()` (the
/// crate's macOS `Platform`, which performs the same trust check).
pub(crate) fn create_driver() -> Result<Box<dyn rpa_native_input::Driver>, BackendError> {
    if !unsafe { AXIsProcessTrusted() } {
        return Err(BackendError::new(
            "permission_denied",
            "Accessibility (input monitoring) permission is not granted to this \
             process; grant it in System Settings > Privacy & Security > \
             Accessibility and restart the process",
        ));
    }
    rpa_native_input::native_driver().map_err(|e| {
        BackendError::new(
            e.code.to_owned(),
            format!("failed to create macOS input event source: {e}"),
        )
    })
}

/// Pixel dimensions reported by `CGDisplayPixelsWide/High`, if nonzero.
/// Pure query helper; callers must treat the result as informational only
/// (see module docs for the logical-mode caveat).
pub(crate) fn reported_display_pixels(display_id: u32) -> Option<(u32, u32)> {
    let w = unsafe { CGDisplayPixelsWide(display_id) };
    let h = unsafe { CGDisplayPixelsHigh(display_id) };
    if w == 0 || h == 0 {
        None
    } else {
        Some((w as u32, h as u32))
    }
}

unsafe fn session_flag(dict: *const c_void, key: &CStr) -> Option<bool> {
    const UTF8: u32 = 0x0800_0100;
    let k = CFStringCreateWithCString(std::ptr::null(), key.as_ptr(), UTF8);
    if k.is_null() {
        return None;
    }
    let v = CFDictionaryGetValue(dict, k);
    CFRelease(k);
    if v.is_null() {
        None
    } else {
        Some(CFBooleanGetValue(v))
    }
}

/// Refuse to capture/inject while the screen is locked, the session is not
/// on the console, or the display is asleep: otherwise CoreGraphics can hand
/// back a stale pre-lock frame and input would go to the login window. The
/// agent never enters a password; the user must unlock.
pub(crate) fn session_blocked(display_id: u32) -> Option<BackendError> {
    unsafe {
        let dict = CGSessionCopyCurrentDictionary();
        if !dict.is_null() {
            let locked = session_flag(dict, c"CGSSessionScreenIsLocked");
            let on_console = session_flag(dict, c"kCGSSessionOnConsoleKey");
            CFRelease(dict);
            if locked == Some(true) {
                return Some(BackendError::new(
                    "screen_locked",
                    "The screen is locked. The user must unlock it manually; the agent \
                     never enters a password. No capture or input was performed.",
                ));
            }
            if on_console == Some(false) {
                return Some(BackendError::new(
                    "session_not_on_console",
                    "This login session is not on the console (fast user switching); \
                     capture and input are unavailable until it returns.",
                ));
            }
        }
        if CGDisplayIsAsleep(display_id) {
            return Some(BackendError::new(
                "display_asleep",
                "The display is asleep; wake it (move the mouse) and retry.",
            ));
        }
    }
    None
}

/// Capture the target display as PNG, fully in memory (no subprocess).
/// Returns the encoded bytes and the ACTUAL pixel dimensions of the image
/// CoreGraphics produced — those are authoritative.
pub(crate) fn capture_screen(target: &TargetScreen) -> Result<(Vec<u8>, u32, u32), BackendError> {
    let img = capture_screen_rgba(target)?;
    encode_png(img.width(), img.height(), img.into_raw()).map_err(BackendError::from)
}

/// The screenshots crate already converts native BGRA and padded rows into
/// packed RGBA8. Retain its channel order and top-left pixel orientation.
/// Both legacy PNG callers and raw observations use the same permission,
/// lock-state, and backing-resolution checks.
pub(crate) fn capture_screen_rgba(target: &TargetScreen) -> Result<image::RgbaImage, BackendError> {
    if !unsafe { CGPreflightScreenCaptureAccess() } {
        return Err(BackendError::new(
            "screen_capture_denied",
            "Screen Recording permission is not granted to this process; grant \
             it in System Settings > Privacy & Security > Screen Recording \
             and restart the process",
        ));
    }
    let id = target.display_info.id;
    if let Some(e) = session_blocked(id) {
        return Err(e);
    }
    // Bound the expected backing frame before asking the OS/library to
    // allocate it; actual dimensions can differ on scaled display modes.
    super::capture::validate_rgba_size(target.capture_width, target.capture_height)?;
    let screen = screenshots::Screen::new(&target.display_info);
    let img = screen.capture().map_err(|e| {
        BackendError::from(ScreenCaptureError::Failed(format!(
            "CoreGraphics screen capture failed for display {id}: {e}"
        )))
    })?;
    let (w, h) = img.dimensions();
    super::capture::validate_rgba_size(w, h)?;

    // Sanity cross-check only: CGDisplayPixelsWide/High may report a
    // logical-mode size SMALLER than the rendered backing store (scaled
    // display modes), so only fail when it claims MORE pixels than we got —
    // that combination would mean our capture is genuinely short.
    if let Some((pw, ph)) = reported_display_pixels(id) {
        if (pw as u64) * (ph as u64) > (w as u64) * (h as u64) {
            return Err(BackendError::from(ScreenCaptureError::Failed(format!(
                "capture {w}x{h} has fewer pixels than CGDisplayPixelsWide/High reports ({pw}x{ph}) for display {id}"
            ))));
        }
    }
    Ok(img)
}
