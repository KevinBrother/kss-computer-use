//! Pure terminal-code regressions; no native registration or application IO.
use super::HotkeyStatus;

const KNOWN: [(&str, &str); 20] = [
    (
        "XKB/core map validity changed; emergency registration revoked",
        "map_validity_changed",
    ),
    (
        "combined/structural/unknown XKB scratch notification",
        "scratch_combined_notice",
    ),
    (
        "core modifier notification is not a scratch update",
        "scratch_core_modifier",
    ),
    (
        "XKB scratch range overlaps emergency dependency",
        "scratch_dependency",
    ),
    (
        "XKB scratch edit changes grabs/physical identity/state dependencies",
        "scratch_identity_delta",
    ),
    (
        "XKB scratch symbols changed core layout",
        "scratch_core_layout",
    ),
    (
        "scratch action delta is not inert NoAction data",
        "scratch_action_delta",
    ),
    (
        "scratch behavior is not inert default behavior",
        "scratch_behavior_delta",
    ),
    (
        "XKB scratch delta exceeds announced safe fields/range",
        "scratch_semantic_delta",
    ),
    (
        "XKB invalidation already pending before coherent observation",
        "coherent_pending_invalidation",
    ),
    (
        "XKB invalidation/companion during coherent observation",
        "coherent_companion_invalidation",
    ),
    (
        "XKB complete observations A/B are not identical",
        "observation_unstable",
    ),
    (
        "XKB NKN is not an eligible same-identity observation trigger",
        "nkn_identity",
    ),
    (
        "XKB full NKN configuration differs from authorized baseline",
        "nkn_semantic_delta",
    ),
    (
        "XKB registration generation changed during observation",
        "generation_changed",
    ),
    (
        "XKB captured a different registration generation",
        "captured_generation_changed",
    ),
    (
        "XKB aggregate coherent queue poll budget exhausted",
        "coherent_queue_bound",
    ),
    (
        "XKB semantic capture expired/stopped/failed",
        "capture_aborted",
    ),
    (
        "X11 hotkey operation timed out; connection shut down",
        "deadline",
    ),
    (
        "X11 hotkey worker terminated during setup/event handling",
        "worker_terminated",
    ),
];

#[test]
fn terminal_known_reasons_are_exact_static_codes() {
    let mut codes = std::collections::BTreeSet::new();
    for (reason, expected) in KNOWN {
        let status = HotkeyStatus::Failed(reason.to_owned());
        assert_eq!(status.terminal_codes(), ("failed", expected));
        assert!(codes.insert(expected));
    }
    assert_eq!(codes.len(), 20);
}

#[test]
fn terminal_status_payloads_never_escape() {
    const SENTINEL: &str = "PRIVATE_SENTINEL\nstatus=forged reason=forged";
    for (status, expected) in [
        (HotkeyStatus::Armed(SENTINEL), ("armed", "none")),
        (HotkeyStatus::Unsupported(SENTINEL), ("unsupported", "none")),
        (
            HotkeyStatus::Failed(SENTINEL.to_owned()),
            ("failed", "other"),
        ),
    ] {
        let actual = status.terminal_codes();
        assert_eq!(actual, expected);
        assert!(!actual.0.contains("SENTINEL"));
        assert!(!actual.1.contains("SENTINEL"));
    }
}

#[test]
fn terminal_unknown_and_near_match_reasons_are_other() {
    for reason in ["", "unknown", "map_validity_changed", "PRIVATE_SENTINEL"] {
        assert_eq!(
            HotkeyStatus::Failed(reason.to_owned()).terminal_codes(),
            ("failed", "other")
        );
    }
    for (reason, _) in KNOWN {
        for changed in [
            format!("{reason} suffix"),
            format!("{reason}\nPRIVATE_SENTINEL"),
            format!("prefix {reason}"),
            reason[..reason.len() - 1].to_owned(),
            reason.to_ascii_uppercase(),
        ] {
            assert_ne!(changed, reason);
            assert_eq!(
                HotkeyStatus::Failed(changed).terminal_codes(),
                ("failed", "other")
            );
        }
    }
}

#[test]
fn terminal_code_vocabulary_and_line_bound_are_finite() {
    let mut statuses = vec![
        HotkeyStatus::Armed("ignored"),
        HotkeyStatus::Unsupported("ignored"),
        HotkeyStatus::Failed("unknown".to_owned()),
    ];
    statuses.extend(
        KNOWN
            .iter()
            .map(|(reason, _)| HotkeyStatus::Failed((*reason).to_owned())),
    );
    let allowed_reasons: std::collections::BTreeSet<_> = KNOWN
        .iter()
        .map(|(_, code)| *code)
        .chain(["none", "other"])
        .collect();
    let mut actual_codes = vec![("absent", "none")];
    actual_codes.extend(statuses.iter().map(HotkeyStatus::terminal_codes));
    for (status, reason) in actual_codes {
        assert!(["armed", "unsupported", "failed", "absent"].contains(&status));
        assert!(allowed_reasons.contains(reason));
        assert!(status.is_ascii() && reason.is_ascii());
        assert!(status
            .bytes()
            .chain(reason.bytes())
            .all(|c| c.is_ascii_lowercase() || c == b'_'));
        for hotkey_flag in [false, true] {
            for shutdown_flag in [false, true] {
                // Integration/once-only placement is reviewed separately in the bin diff.
                let line = format!("[kss-computer-use-host] hotkey_terminal status={status} reason={reason} hotkey_flag={hotkey_flag} shutdown_flag={shutdown_flag}\n");
                assert!(line.is_ascii());
                assert!(line.len() < 192);
                assert_eq!(line.bytes().filter(|b| *b == b'\n').count(), 1);
            }
        }
    }
}
