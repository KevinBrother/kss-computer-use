//! Batch admission only; never cache a mapping or skip dispatch-time checks.
use super::{codes, Action, Backend, ToolError};
use crate::backend::parse_key;
use crate::runtime::batch::Batch;
use rpa_native_input::KeyboardInput;

pub(super) fn available(platform: &str) -> bool {
    // No verified, read-only foreground-layout preflight on Windows; Linux/X11
    // text may require a guarded keymap mutation. Do not probe either by input.
    matches!(platform, "macos" | "mock") || (cfg!(test) && platform == "fake")
}

/// Pointer-to-text handoffs cannot prove which widget will receive the text.
/// Enable only for an explicitly opted-in synthetic macOS fixture or mock.
pub(super) fn click_text_available(platform: &str) -> bool {
    match platform {
        "macos" => {
            std::env::var_os("RPA_COMPUTER_SYNTHETIC_CLICK_TEXT").as_deref()
                == Some(std::ffi::OsStr::new("1"))
        }
        "mock" => true,
        "fake" => cfg!(test),
        _ => false,
    }
}

pub(super) fn check(backend: &dyn Backend, batch: &Batch) -> Result<(), ToolError> {
    if !available(backend.platform()) {
        return Err(ToolError::new(
            codes::UNSUPPORTED_ACTION,
            "keyboard batch preflight unavailable on this platform; use single steps",
        ));
    }
    if batch.is_click_text() && !click_text_available(backend.platform()) {
        return Err(ToolError::new(
            codes::UNSUPPORTED_ACTION,
            "click_text is restricted to opted-in synthetic fixtures; use single steps",
        ));
    }
    for (index, item) in batch.items().iter().enumerate() {
        let check_key =
            |name: &str| backend.preflight_keyboard(KeyboardInput::Key(parse_key(name)?.key()));
        let result = match item {
            // Sole pointer recipe; validate_step checks its observed position.
            Action::Click { .. } if batch.is_click_text() => Ok(()),
            Action::TextInput { text } => text
                .chars()
                .try_for_each(|ch| backend.preflight_keyboard(KeyboardInput::TextScalar(ch))),
            Action::KeyChord { modifiers, key } => modifiers
                .iter()
                .chain(std::iter::once(key))
                .try_for_each(|k| check_key(k)),
            Action::KeyHold { key, .. } => check_key(key),
            _ => {
                return Err(ToolError::new(
                    codes::INVALID_ACTION,
                    "unsupported keyboard batch item",
                ))
            }
        };
        result.map_err(|e| {
            let e = ToolError::from(e);
            ToolError::new(e.code, format!("batch.actions[{index}]: {}", e.message))
        })?;
    }
    Ok(())
}
