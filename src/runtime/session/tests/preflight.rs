//! Layout-representability tests with a memory-only backend.
use super::*;
use rpa_native_input::{Key, KeyboardInput};

#[test]
fn batch_preflight_rejects_unrepresentable_tail_before_registration() {
    let (mut s, mut b, c) = setup(32, 32);
    let basis = observe(&mut s, &mut b, &c).meta.observation_id;
    for (unavailable, tail) in [
        (
            KeyboardInput::Key(Key::Character('1')),
            json!({"kind":"key_chord","modifiers":["cmd"],"key":"1"}),
        ),
        (
            KeyboardInput::TextScalar('文'),
            json!({"kind":"text_input","text":"a文"}),
        ),
    ] {
        b.unavailable = Some(unavailable);
        let recipe = json!({"kind":"batch","actions":[{"kind":"key_hold","key":"tab","duration_ms":0},tail]});
        let record = step(&mut s, &mut b, &c, "r", &basis, recipe);
        assert_eq!(record.input_outcome, InputOutcome::NotStarted);
        assert_eq!(record.error.unwrap().code, codes::INVALID_ACTION);
        assert_eq!(b.inject_calls, 0);
        assert_eq!(b.release_all_calls(), 0);
        assert_eq!(s.input_sequence, 0);
        assert!(!s.requests.contains_key("r"));
        assert_eq!(
            s.get_result("r").unwrap_err().code,
            codes::REQUEST_NOT_FOUND
        );
    }
}

#[test]
fn batch_preflight_excludes_unchecked_platforms_even_when_client_ignores_capabilities() {
    let (mut s, mut b, c) = setup(32, 32);
    let basis = observe(&mut s, &mut b, &c).meta.observation_id;
    for platform in ["linux", "windows", "unknown", "macos", "mock"] {
        assert_eq!(
            capabilities(platform)["actions"]
                .as_array()
                .unwrap()
                .contains(&json!("batch")),
            matches!(platform, "macos" | "mock")
        );
        if !matches!(platform, "macos" | "mock") {
            b.platform = platform; // fake would otherwise accept every character
            let recipe = json!({"kind":"batch","actions":[{"kind":"text_input","text":"a"}]});
            let record = step(&mut s, &mut b, &c, "r", &basis, recipe);
            assert_eq!(record.input_outcome, InputOutcome::NotStarted);
            assert_eq!(record.error.unwrap().code, codes::UNSUPPORTED_ACTION);
            assert_eq!(b.inject_calls, 0);
            assert!(!s.requests.contains_key("r"));
        }
    }
}
