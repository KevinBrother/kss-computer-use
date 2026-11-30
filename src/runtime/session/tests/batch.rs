//! Exercise the real step envelope with a memory-only keyboard and screen.
use super::*;
use crate::runtime::testutil::Recorded;

fn text(s: &str) -> Value {
    json!({"kind":"text_input","text":s})
}
fn batch(items: Vec<Value>) -> Value {
    json!({"kind":"batch","actions":items})
}
fn sample() -> Value {
    batch(vec![
        json!({"kind":"key_chord","modifiers":["cmd"],"key":"l"}),
        text("地址"),
        json!({"kind":"key_hold","key":"enter","duration_ms":0}),
    ])
}
fn statuses(record: &StepRecord) -> Vec<String> {
    record.to_json(false)["batch_items"]
        .as_array()
        .expect("ordered batch report")
        .iter()
        .enumerate()
        .map(|(i, item)| {
            assert_eq!(item["index"], i);
            item["input_outcome"].as_str().unwrap().to_owned()
        })
        .collect()
}

#[test]
fn batch_dispatches_one_ordered_sequence_with_one_capture_and_no_replay() {
    let (mut s, mut b, c) = setup(32, 32);
    let basis = observe(&mut s, &mut b, &c).meta.observation_id;
    b.recorded.clear();
    let first = step(&mut s, &mut b, &c, "r", &basis, sample());
    assert_eq!(
        first.input_outcome,
        InputOutcome::Dispatched,
        "{:?}",
        first.error
    );
    assert_eq!(statuses(&first), ["dispatched"; 3]);
    assert_eq!(first.events_total, 8);
    assert_eq!(
        b.recorded
            .iter()
            .filter(|e| **e == Recorded::Capture)
            .count(),
        1
    );
    assert_eq!(first.observation.as_ref().unwrap().input_sequence, 1);
    assert!(s.result_image("r").is_some());
    assert!(matches!(b.events()[4], InputEvent::Text {text} if text == "地"));
    assert!(matches!(b.events()[5], InputEvent::Text {text} if text == "址"));
    assert!(
        matches!(b.events()[6], InputEvent::Key {key, direction: crate::backend::Direction::Press} if key == "enter")
    );
    let calls = b.recorded.len();
    let replay = step(&mut s, &mut b, &c, "r", &basis, sample());
    assert_eq!(first.to_json(true), replay.to_json(true));
    assert_eq!(s.get_result("r").unwrap(), first.to_json(true));
    let mut changed = sample();
    changed["actions"][1] = text("other");
    assert_eq!(
        step(&mut s, &mut b, &c, "r", &basis, changed)
            .error
            .unwrap()
            .code,
        codes::REQUEST_CONFLICT
    );
    assert_eq!(calls, b.recorded.len());
    // A fresh id is not a license to replay on the pre-batch screen.
    assert_eq!(
        step(&mut s, &mut b, &c, "new", &basis, sample())
            .error
            .unwrap()
            .code,
        codes::STALE_OBSERVATION
    );
    assert_eq!(b.inject_calls, 8);
}

#[test]
fn batch_rejects_invalid_tail_and_aggregate_limits_before_any_effect() {
    let (mut s, mut b, c) = setup(32, 32);
    let basis = observe(&mut s, &mut b, &c).meta.observation_id;
    for invalid in [
        batch(vec![]),
        batch(vec![text("a"); 9]),
        batch(vec![text(&"文".repeat(4096)), text("a")]),
        json!({"kind":"batch","actions":[text("a")],"repeat":2}),
    ]
    .into_iter()
    .chain(
        [
            text(""),
            text("tab\there"),
            text("newline\nhere"),
            text("control\0"),
            json!({"kind":"text_input","method":"paste","text":"x"}),
            json!({"kind":"key_hold","key":"enter","duration_ms":1}),
            json!({"kind":"key_hold","key":"z","duration_ms":0}),
            json!({"kind":"key_chord","key":"unknown","modifiers":["cmd"]}),
            json!({"kind":"key_chord","key":"a","modifiers":["cmd","meta"]}),
            json!({"kind":"click","position":[1,1]}),
            json!({"kind":"observe"}),
            json!({"kind":"key_chord","key":format!("{}a", " ".repeat(10000)),"modifiers":["cmd"]}),
            batch(vec![text("b")]),
        ]
        .into_iter()
        .map(|bad| batch(vec![text("first"), bad])),
    ) {
        let r = step(&mut s, &mut b, &c, "r", &basis, invalid);
        assert_eq!(r.error.unwrap().code, codes::INVALID_ACTION);
        assert_eq!(r.input_outcome, InputOutcome::NotStarted);
        assert_eq!(s.input_sequence, 0);
        assert_eq!(b.inject_calls, 0);
    }
    assert_eq!(
        step(&mut s, &mut b, &c, "r", &basis, batch(vec![text("a"); 8])).input_outcome,
        InputOutcome::Dispatched
    );
}

#[test]
fn batch_first_failed_inject_marks_its_item_partial_and_never_resumes() {
    let (mut s, mut b, c) = setup(32, 32);
    let basis = observe(&mut s, &mut b, &c).meta.observation_id;
    b.fail_inject_at
        .push_back((4, be("input_error", "first text event failed")));
    let r = step(&mut s, &mut b, &c, "r", &basis, sample());
    assert_eq!(r.input_outcome, InputOutcome::Partial);
    assert_eq!(statuses(&r), ["dispatched", "partial", "skipped"]);
    assert_eq!(r.cleanup_outcome, CleanupOutcome::Released);
    assert_eq!(b.inject_calls, 5);
    let replay = step(&mut s, &mut b, &c, "r", &basis, sample());
    assert_eq!(replay.to_json(true), r.to_json(true));
    assert_eq!(b.inject_calls, 5);
}

#[test]
fn batch_capture_failure_after_return_is_never_retried() {
    let (mut s, mut b, c) = setup(32, 32);
    let basis = observe(&mut s, &mut b, &c).meta.observation_id;
    b.fail_capture_after = Some(1);
    let r = step(&mut s, &mut b, &c, "r", &basis, sample());
    assert_eq!(r.observation_outcome, ObservationOutcome::Failed);
    assert_eq!(r.input_outcome, InputOutcome::Dispatched);
    assert_eq!(statuses(&r), ["dispatched"; 3]);
    assert!(s.result_image("r").is_none());
    assert_eq!(
        step(&mut s, &mut b, &c, "r", &basis, sample()).to_json(false),
        r.to_json(false)
    );
    assert_eq!(b.inject_calls, 8);
    assert_eq!(
        b.recorded
            .iter()
            .filter(|e| **e == Recorded::Capture)
            .count(),
        2
    );
}

#[test]
fn batch_cleanup_does_not_complete_failed_chord_or_run_later_return() {
    let (mut s, mut b, c) = setup(32, 32);
    let basis = observe(&mut s, &mut b, &c).meta.observation_id;
    b.fail_inject_at
        .push_back((1, be("input_error", "letter press failed")));
    b.fail_release_all = Some(be("release_error", "cleanup failed"));
    let r = step(&mut s, &mut b, &c, "r", &basis, sample());
    assert_eq!(statuses(&r), ["partial", "skipped", "skipped"]);
    assert_eq!(r.cleanup_outcome, CleanupOutcome::Failed);
    assert_eq!(s.state, SessionState::Faulted);
    assert_eq!(r.events_completed, vec![0, 3]); // modifier down + cleanup release
    assert_eq!(b.inject_calls, 3);
    assert_eq!(r.observation_outcome, ObservationOutcome::Skipped);
    assert_eq!(
        step(&mut s, &mut b, &c, "r", &basis, sample()).to_json(false),
        r.to_json(false)
    );
    assert_eq!(b.inject_calls, 3);
}

#[test]
fn batch_handoff_waits_once_between_items_never_inside_or_after_them() {
    use crate::runtime::{
        actions::parse_action,
        plan::{compile_plan, PlanEvent},
    };
    let recipe = sample();
    let items = recipe["actions"].as_array().unwrap();
    for len in 1..=items.len() {
        let plan = compile_plan(&parse_action(&batch(items[..len].to_vec())).unwrap(), 1);
        let mut expected = Vec::new();
        assert_eq!(plan.batch_spans.len(), len);
        for (i, item) in items[..len].iter().enumerate() {
            if i > 0 {
                expected.push(PlanEvent::Sleep(100));
            }
            let start = expected.len();
            expected.extend(compile_plan(&parse_action(item).unwrap(), 1).events);
            assert_eq!(plan.batch_spans[i].events, start..expected.len());
        }
        assert_eq!(plan.events, expected);
    }
}

#[test]
fn batch_handoff_insufficient_budget_stops_after_completed_item() {
    let (mut s, mut b, c) = setup(32, 32);
    let basis = observe(&mut s, &mut b, &c).meta.observation_id;
    let mut ctx = StepContext {
        backend: &mut b,
        cancel: c,
        config: execute::ExecutionConfig {
            input_budget: Duration::from_millis(50),
            settle_delay: Duration::ZERO,
            ..execute::ExecutionConfig::production()
        },
    };
    let r = execute_step(&mut s, &mut ctx, "r", &basis, &sample());
    assert_eq!(r.input_outcome, InputOutcome::Partial);
    assert_eq!(r.error.as_ref().unwrap().code, codes::DEADLINE_EXCEEDED);
    assert_eq!(statuses(&r), ["dispatched", "skipped", "skipped"]);
    assert_eq!(b.inject_calls, 4); // No text or Return made it to the OS.
}

#[test]
fn batch_cancel_between_or_inside_items_never_dispatches_a_suffix() {
    for (n, expected) in [
        (0, ["skipped", "skipped", "skipped"]),
        (1, ["partial", "skipped", "skipped"]),
        (4, ["dispatched", "skipped", "skipped"]),
        (6, ["dispatched", "dispatched", "skipped"]),
    ] {
        let (mut s, mut b, c) = setup(32, 32);
        let basis = observe(&mut s, &mut b, &c).meta.observation_id;
        c.store(n == 0, Ordering::SeqCst);
        let mut ctx = StepContext {
            backend: &mut b,
            cancel: c.clone(),
            config: execute::ExecutionConfig {
                cancel_after_injects: Some(n),
                settle_delay: Duration::ZERO,
                ..execute::ExecutionConfig::production()
            },
        };
        let r = execute_step(&mut s, &mut ctx, "r", &basis, &sample());
        assert!(r.cancelled);
        assert_eq!(statuses(&r), expected);
        assert_eq!(b.inject_calls, n);
        assert!(b.held_keys.is_empty());
    }
}
