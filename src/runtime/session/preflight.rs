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

pub(super) fn check(backend: &dyn Backend, batch: &Batch) -> Result<(), ToolError> {
    if !available(backend.platform()) {
        return Err(ToolError::new(
            codes::UNSUPPORTED_ACTION,
            "keyboard batch preflight unavailable on this platform; use single steps",
        ));
    }
    for (index, item) in batch.items().iter().enumerate() {
        let check_key =
            |name: &str| backend.preflight_keyboard(KeyboardInput::Key(parse_key(name)?.key()));
        let result = match item {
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
