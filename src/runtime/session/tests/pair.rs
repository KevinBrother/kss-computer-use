//! Session admission, mapping and idempotency on a memory-only desktop.
use super::*;
use crate::backend::Direction;
use crate::runtime::testutil::Recorded;
use rpa_native_input::KeyboardInput;

fn recipe(pos: [i32; 2], text: &str) -> Value {
    json!({"kind":"batch","actions":[{"kind":"click","position":pos},{"kind":"text_input","text":text}]})
}

#[test]
fn pair_uses_latest_image_mapping_once_with_no_replay() {
    let (mut s, mut b, c) = setup(32, 32);
    let old = observe(&mut s, &mut b, &c).meta.observation_id;
    let obs = observe(&mut s, &mut b, &c);
    let a = recipe([16, 16], "界");
    let stale = step(&mut s, &mut b, &c, "r", &old, a.clone());
    assert_eq!(stale.error.unwrap().code, codes::STALE_OBSERVATION);
    assert_eq!(b.inject_calls, 0);
    b.recorded.clear();
    let first = step(&mut s, &mut b, &c, "r", &obs.meta.observation_id, a.clone());
    assert_eq!(
        first.input_outcome,
        InputOutcome::Dispatched,
        "{:?}",
        first.error
    );
    let (x, y) = obs.map.to_native([16, 16]);
    assert_eq!(
        b.events(),
        [
            &InputEvent::Move { x, y },
            &InputEvent::Button {
                position: Some((x, y)),
                button: "left".into(),
                direction: Direction::Press,
                click_count: 1
            },
            &InputEvent::Button {
                position: Some((x, y)),
                button: "left".into(),
                direction: Direction::Release,
                click_count: 1
            },
            &InputEvent::Text { text: "界".into() }
        ]
    );
    assert_eq!(
        first.to_json(true)["batch_items"],
        json!([{"index":0,"kind":"click","input_outcome":"dispatched"},{"index":1,"kind":"text_input","input_outcome":"dispatched"}])
    );
    assert_eq!(
        b.recorded
            .iter()
            .filter(|e| **e == Recorded::Capture)
            .count(),
        1
    );
    let calls = b.recorded.len();
    assert_eq!(
        step(&mut s, &mut b, &c, "r", &obs.meta.observation_id, a).to_json(true),
        first.to_json(true)
    );
    assert_eq!(
        step(
            &mut s,
            &mut b,
            &c,
            "r",
            &obs.meta.observation_id,
            recipe([0, 0], "other")
        )
        .error
        .unwrap()
        .code,
        codes::REQUEST_CONFLICT
    );
    assert_eq!(calls, b.recorded.len());
    assert_eq!(
        step(
            &mut s,
            &mut b,
            &c,
            "fresh-id",
            &obs.meta.observation_id,
            recipe([16, 16], "界")
        )
        .error
        .unwrap()
        .code,
        codes::STALE_OBSERVATION
    );
    assert_eq!(b.inject_calls, 4);
}

#[test]
fn pair_rejects_bad_position_or_untypable_suffix_without_registering_or_moving() {
    let (mut s, mut b, c) = setup(32, 32);
    let obs = observe(&mut s, &mut b, &c).meta.observation_id;
    b.unavailable = Some(KeyboardInput::TextScalar('界'));
    for (a, why) in [
        (recipe([32, 0], "x"), "position"),
        (recipe([-1, 0], "x"), "position"),
        (recipe([1, 1], "a界"), "unavailable"),
        (recipe([1, 1], "a\n"), "single-line"),
    ] {
        let r = step(&mut s, &mut b, &c, "pair", &obs, a);
        let err = r.error.unwrap();
        assert_eq!(err.code, codes::INVALID_ACTION);
        assert!(err.message.contains(why), "{}", err.message);
        assert_eq!(r.input_outcome, InputOutcome::NotStarted);
        assert_eq!(s.input_sequence, 0);
        assert!(!s.requests.contains_key("pair"));
        assert_eq!(b.inject_calls, 0);
    }
}

#[test]
fn pair_stop_after_press_or_failed_text_preserves_cleanup_and_replay() {
    for stop in [true, false] {
        let (mut s, mut b, c) = setup(32, 32);
        let obs = observe(&mut s, &mut b, &c).meta.observation_id;
        if !stop {
            b.fail_inject_at
                .push_back((3, be("input_error", "text delivery uncertain")));
        }
        let mut ctx = StepContext {
            backend: &mut b,
            cancel: c.clone(),
            config: execute::ExecutionConfig {
                cancel_after_injects: stop.then_some(2),
                settle_delay: Duration::ZERO,
                ..execute::ExecutionConfig::production()
            },
        };
        let a = recipe([1, 1], "ab");
        let r = execute_step(&mut s, &mut ctx, "pair", &obs, &a);
        assert_eq!(r.input_outcome, InputOutcome::Partial, "{:?}", r.error);
        assert_eq!(r.cleanup_outcome, CleanupOutcome::Released);
        let statuses = r.to_json(false)["batch_items"]
            .as_array()
            .unwrap()
            .iter()
            .map(|i| i["input_outcome"].as_str().unwrap().to_owned())
            .collect::<Vec<_>>();
        assert_eq!(
            statuses,
            if stop {
                ["partial", "skipped"]
            } else {
                ["dispatched", "partial"]
            }
        );
        assert!(b
            .events()
            .iter()
            .all(|ev| !matches!(ev, InputEvent::Text { .. })));
        assert_eq!(b.release_all_calls(), 1);
        let calls = b.inject_calls;
        assert_eq!(
            step(&mut s, &mut b, &c, "pair", &obs, a).to_json(false),
            r.to_json(false)
        );
        assert_eq!(calls, b.inject_calls);
    }
}

#[test]
fn pair_rejects_letterbox_and_uses_region_map_not_whole_image() {
    use rpa_display_topology::{CapturePlan, ObservationMapping, PixelRect, PixelSize, Selection};
    let (mut s, mut b, c) = setup(32, 32);
    let obs = observe(&mut s, &mut b, &c).meta.observation_id;
    let topology = b.display_snapshot().unwrap().unwrap();
    let plan = CapturePlan::new(
        &topology,
        Selection::Primary,
        crate::backend::display::budget::requested(32, 32).unwrap(),
    )
    .unwrap();
    // Model a letterboxed frame on the same topology: pixels above row 8
    // are visible image pixels but deliberately not an input surface.
    let map = ObservationMapping::new(
        &plan,
        PixelSize {
            width: 32,
            height: 32,
        },
        Some(PixelRect {
            x: 0,
            y: 8,
            width: 32,
            height: 16,
        }),
    )
    .unwrap();
    s.current_observation.as_mut().unwrap().regions = Some(Arc::new(map));
    let r = step(&mut s, &mut b, &c, "r", &obs, recipe([16, 7], "x"));
    assert_eq!(r.input_outcome, InputOutcome::NotStarted);
    assert_eq!(r.error.unwrap().code, codes::INVALID_ACTION);
    assert_eq!(b.inject_calls, 0);
    assert!(!s.requests.contains_key("r"));
    let r = step(&mut s, &mut b, &c, "r", &obs, recipe([16, 8], "x"));
    assert_eq!(r.input_outcome, InputOutcome::Dispatched, "{:?}", r.error);
    assert_eq!(b.events()[0], &InputEvent::Move { x: 800, y: 0 });
}

#[test]
fn pair_is_rejected_on_non_opted_in_native_platforms_without_registration() {
    let (mut s, mut b, c) = setup(32, 32);
    let basis = observe(&mut s, &mut b, &c).meta.observation_id;
    for platform in ["windows", "linux", "unknown", "macos"] {
        if platform == "macos"
            && std::env::var("RPA_COMPUTER_SYNTHETIC_CLICK_TEXT").as_deref() == Ok("1")
        {
            continue;
        }
        b.platform = platform;
        let r = step(&mut s, &mut b, &c, "r", &basis, recipe([1, 1], "test"));
        assert_eq!(r.input_outcome, InputOutcome::NotStarted);
        assert_eq!(r.error.unwrap().code, codes::UNSUPPORTED_ACTION);
        assert_eq!(b.inject_calls, 0);
        assert!(!s.requests.contains_key("r"));
    }
}
