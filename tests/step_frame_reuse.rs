//! A delivered step frame is the next basis, not a cue to capture again.

#[path = "contract/support.rs"]
mod support;

use kss_computer_use::runtime::tool_definitions;
use serde_json::json;
use support::*;

#[test]
fn tool_guidance_identifies_the_step_basis_without_a_redundant_observe() {
    let defs = tool_definitions();
    let step = defs
        .iter()
        .find(|tool| tool.name == "computer_step")
        .unwrap();
    assert!(
        step.description.contains("observation.observation_id"),
        "name the actual nested ID in a step reply"
    );
    assert!(
        step.description.contains("no extra computer_observe"),
        "do not require a separate capture after a usable step frame"
    );
    for tool in &defs {
        assert!(
            !tool
                .description
                .contains("after any successful or partial step, call computer_observe"),
            "{} still contradicts step frame reuse",
            tool.name
        );
    }
}

#[test]
fn second_move_uses_the_frame_and_id_delivered_by_the_first() {
    let mut h = harness_with(MockBackend::new(32, 24));
    let session = open_session(&mut h.runtime);
    let initial = observe(&mut h.runtime, &session);
    let initial_id = initial["observation_id"].as_str().unwrap();
    // The post-action capture has a different width. Its right edge is not
    // even a valid target in the initial frame.
    {
        let mut mock = h.mock.lock().unwrap();
        mock.default_capture.width = 64;
        mock.default_capture.png = tiny_png(64, 24);
    }
    let first = h.runtime.call(
        "computer_step",
        step_args(
            &session,
            "first",
            initial_id,
            json!({"kind":"move", "position":[5,5]}),
        ),
    );
    assert!(!first.is_error, "{:?}", first.data);
    assert_eq!(first.data["observation_outcome"], "available");
    let frame = image::load_from_memory(first.image_png.as_ref().expect("step image")).unwrap();
    let observation = &first.data["observation"];
    assert_eq!(frame.width(), 64);
    assert_eq!(observation["width_px"], frame.width());
    let id = observation["observation_id"].as_str().unwrap();
    assert_ne!(id, initial_id);

    let second = h.runtime.call(
        "computer_step",
        step_args(
            &session,
            "second",
            id,
            json!({"kind":"move", "position":[frame.width() - 1,5]}),
        ),
    );
    assert!(!second.is_error, "{:?}", second.data);
    assert_eq!(second.data["input_outcome"], "dispatched");
    assert!(second.image_png.is_some());
    assert_eq!(h.mock.lock().unwrap().inject_count(), 2);

    let stale = h.runtime.call(
        "computer_step",
        step_args(
            &session,
            "stale",
            id,
            json!({"kind":"move", "position":[8,8]}),
        ),
    );
    assert_eq!(error_code(&stale), "stale_observation");
    assert_eq!(h.mock.lock().unwrap().inject_count(), 2);
}
