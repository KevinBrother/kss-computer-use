//! Deterministic process changes on a primary-only desktop (the macOS dispatch path).
use super::*;
use crate::backend::Direction;
use crate::runtime::testutil::Recorded;

fn pair() -> Value {
    json!({"kind":"batch", "actions":[{"kind":"click","position":[1,1]}, {"kind":"text_input","text":"abc"}]})
}

#[test]
fn unstable_or_unknown_capture_still_observes_but_cannot_authorize_pair() {
    for samples in [
        [None, None],
        [Some(1), None],
        [None, Some(1)],
        [Some(2), Some(1)],
    ] {
        let (mut s, mut b, c) = setup(32, 32);
        b.legacy_display = true;
        b.foreground_samples.extend(samples);
        let obs = observe(&mut s, &mut b, &c);
        assert!(obs.regions.is_none());
        let probes: Vec<_> = b
            .recorded
            .iter()
            .filter(|x| matches!(x, Recorded::Capture | Recorded::ForegroundProbe))
            .cloned()
            .collect();
        assert_eq!(
            probes,
            [
                Recorded::ForegroundProbe,
                Recorded::Capture,
                Recorded::ForegroundProbe
            ]
        );
        assert!(!obs.to_json().to_string().contains("foreground"));
        let r = step(
            &mut s,
            &mut b,
            &c,
            "request",
            &obs.meta.observation_id,
            pair(),
        );
        assert_eq!(r.error.unwrap().code, "foreground_unverified");
        assert_eq!(r.input_outcome, InputOutcome::NotStarted);
        assert_eq!(b.inject_calls, 0);
    }
}

#[test]
fn every_forward_event_is_guarded_but_cleanup_and_result_lookup_are_not() {
    // move, down, up, three scalars. Test every boundary including right before up.
    for legacy in [true, false] {
        for before_event in 0..6 {
            for mismatch in [None, Some(2)] {
                let (mut s, mut b, c) = setup(32, 32);
                b.legacy_display = legacy;
                let obs = observe(&mut s, &mut b, &c).meta.observation_id;
                b.foreground_samples.extend(vec![Some(1); before_event]);
                b.foreground_samples.push_back(mismatch);
                let r = step(&mut s, &mut b, &c, "request", &obs, pair());
                assert_eq!(
                    r.error.as_ref().map(|e| e.code),
                    Some("foreground_unverified"),
                    "event {before_event}"
                );
                let partial = before_event > 0;
                assert_eq!(
                    r.input_outcome,
                    if partial {
                        InputOutcome::Partial
                    } else {
                        InputOutcome::NotStarted
                    }
                );
                assert_eq!(
                    r.cleanup_outcome,
                    if partial {
                        CleanupOutcome::Released
                    } else {
                        CleanupOutcome::NotNeeded
                    }
                );
                assert_eq!(b.release_all_calls(), usize::from(partial));
                assert_eq!(
                    b.inject_calls,
                    before_event + usize::from(before_event == 2)
                );
                if before_event == 2 {
                    assert!(matches!(
                        b.events().last(),
                        Some(InputEvent::Button {
                            direction: Direction::Release,
                            ..
                        })
                    ));
                }
                let sent: String = b
                    .events()
                    .iter()
                    .filter_map(|e| match e {
                        InputEvent::Text { text } => Some(text.as_str()),
                        _ => None,
                    })
                    .collect();
                assert_eq!(sent, &"abc"[..before_event.saturating_sub(3)]);
                let log_len = b.recorded.len();
                assert_eq!(
                    s.get_result("request").unwrap()["error"]["code"],
                    "foreground_unverified"
                );
                assert_eq!(
                    step(&mut s, &mut b, &c, "request", &obs, pair()).to_json(false),
                    r.to_json(false)
                );
                assert_eq!(b.recorded.len(), log_len, "replay cannot touch the backend");
            }
        }
    }
}

#[test]
fn ordinary_actions_do_not_require_a_foreground_identity() {
    for a in [
        json!({"kind":"click","position":[1,1]}),
        json!({"kind":"text_input","text":"a"}),
        json!({"kind":"batch","actions":[{"kind":"text_input","text":"a"},{"kind":"text_input","text":"b"}]}),
    ] {
        let (mut s, mut b, c) = setup(32, 32);
        b.legacy_display = true;
        b.foreground_samples.extend([None; 8]);
        let obs = observe(&mut s, &mut b, &c).meta.observation_id;
        let r = step(&mut s, &mut b, &c, "r", &obs, a);
        assert_eq!(r.input_outcome, InputOutcome::Dispatched, "{:?}", r.error);
        assert_eq!(
            b.recorded
                .iter()
                .filter(|r| matches!(r, Recorded::ForegroundProbe))
                .count(),
            4,
            "only the two captures may sample"
        );
    }
}

/// Exercise with the normal environment and with the explicit opt-in in a
/// separate test process. Never mutate the process-wide environment.
#[test]
fn macos_switch_controls_all_observation_probes() {
    let (mut s, mut b, c) = setup(32, 32);
    b.platform = "macos";
    b.legacy_display = true;
    let opted_in = std::env::var_os("RPA_COMPUTER_SYNTHETIC_CLICK_TEXT").as_deref()
        == Some(std::ffi::OsStr::new("1"));
    let obs = observe(&mut s, &mut b, &c);
    assert_eq!(
        b.recorded
            .iter()
            .filter(|r| matches!(r, Recorded::ForegroundProbe))
            .count(),
        if opted_in { 2 } else { 0 }
    );
    let r = step(&mut s, &mut b, &c, "pair", &obs.meta.observation_id, pair());
    assert_eq!(
        r.input_outcome,
        if opted_in {
            InputOutcome::Dispatched
        } else {
            InputOutcome::NotStarted
        }
    );
    if !opted_in {
        assert_eq!(r.error.unwrap().code, codes::UNSUPPORTED_ACTION);
        assert!(!b.recorded.contains(&Recorded::ForegroundProbe));
    }
}

#[test]
fn unsupported_platform_observes_without_any_probe() {
    let (mut s, mut b, c) = setup(32, 32);
    b.platform = "windows";
    observe(&mut s, &mut b, &c);
    assert!(!b.recorded.contains(&Recorded::ForegroundProbe));
}
