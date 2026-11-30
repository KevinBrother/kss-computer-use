//! Primary-only legacy contract used by the macOS desktop backend. Only native
//! geometry, pixels and input are replaced; no live desktop is involved.
#[path = "contract/support.rs"]
mod support;

use serde_json::{json, Value};
use support::*;

#[test]
fn legacy_backend_does_not_advertise_or_silently_select_other_displays() {
    let mut h = harness_with(MockBackend::new(96, 64));
    let described = h.runtime.call("computer_describe", json!({}));
    assert!(!described.is_error, "{}", described.data);
    assert_eq!(described.data["available"], true);
    assert_eq!(described.data["display_selections"], json!(["primary"]));
    assert_eq!(described.data.get("display_topology"), Some(&Value::Null));

    for display in [
        json!({"kind":"desktop"}),
        json!({"kind":"id","id":"secondary"}),
    ] {
        let refused = h.runtime.call("computer_open", json!({"display":display}));
        assert_eq!(error_code(&refused), "unsupported_display_selection");
        assert!(refused.data.get("session_id").is_none());
    }
    let opened = h
        .runtime
        .call("computer_open", json!({"display":{"kind":"primary"}}));
    assert!(!opened.is_error, "{}", opened.data);
    let obs = observe(&mut h.runtime, opened.data["session_id"].as_str().unwrap());
    assert_eq!(obs["surface_id"], opened.data["surface_id"]);
    for field in [
        "displays",
        "topology_generation",
        "selected_display_ids",
        "mapping_regions",
    ] {
        assert!(described.data[field].is_null(), "describe invented {field}");
        assert!(obs[field].is_null(), "observation invented {field}");
    }
}

#[test]
fn retina_last_pixel_never_dispatches_beyond_the_selected_primary() {
    // The screenshot is 192×128 backing pixels but the native target is only
    // 96×64 points. The adjacent screen (if any) begins at x=96 or y=64.
    let mut backend = MockBackend::new(192, 128);
    backend.geometry.input_size = (96, 64);
    backend.default_capture.geometry = backend.geometry.clone();
    let mut h = harness_with(backend);
    let session = open_session(&mut h.runtime);
    let basis = observe(&mut h.runtime, &session);
    assert_eq!(
        (basis["width_px"].as_u64(), basis["height_px"].as_u64()),
        (Some(192), Some(128))
    );
    let step = h.runtime.call(
        "computer_step",
        step_args(
            &session,
            "retina-edge",
            basis["observation_id"].as_str().unwrap(),
            json!({"kind":"move", "position":[191,127]}),
        ),
    );
    assert!(!step.is_error, "{}", step.data);
    assert_eq!(
        h.mock.lock().unwrap().events(),
        ["inject:Move { x: 95, y: 63 }"]
    );
}
