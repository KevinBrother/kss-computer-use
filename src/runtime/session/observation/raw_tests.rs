//! End-to-end legacy-primary observations from synthetic Retina pixels, no OS calls.
use super::*;
use crate::backend::{BackendError, Capture, InputEvent, RawCapture};
use ::image::{Rgba, RgbaImage};

struct RawPrimary {
    live: Geometry,
    captured: Result<Geometry, BackendError>,
    change_after_capture: bool,
}

impl Backend for RawPrimary {
    fn platform(&self) -> &'static str {
        "synthetic"
    }
    fn geometry(&mut self) -> Result<Geometry, BackendError> {
        Ok(self.live.clone())
    }
    fn capture_primary_rgba(&mut self) -> Result<Option<RawCapture>, BackendError> {
        if self.change_after_capture {
            self.live.version = "changed".into();
        }
        Ok(Some(RawCapture {
            pixels: RgbaImage::from_fn(130, 74, |x, y| {
                Rgba([
                    if x < 65 { 244 } else { 12 },
                    30,
                    if y < 37 { 10 } else { 234 },
                    255,
                ])
            }),
            geometry: self.captured.clone()?,
        }))
    }
    fn capture(&mut self) -> Result<Capture, BackendError> {
        Err(BackendError::new(
            "unexpected_png",
            "must not request full-resolution PNG",
        ))
    }
    fn inject(&mut self, _: &InputEvent) -> Result<(), BackendError> {
        unreachable!()
    }
    fn release_all(&mut self) -> Result<(), BackendError> {
        unreachable!()
    }
}

fn setup() -> (RawPrimary, Session, Arc<AtomicBool>) {
    let g = Geometry {
        surface_id: "primary".into(),
        input_origin: (-100, 42),
        input_size: (65, 37),
        version: "s2".into(),
    };
    let session = Session::new("s".into(), g.clone(), (61, 55));
    (
        RawPrimary {
            live: g.clone(),
            captured: Ok(g),
            change_after_capture: false,
        },
        session,
        Arc::new(AtomicBool::new(false)),
    )
}

#[test]
fn bounded_raw_primary_preserves_colors_dimensions_and_point_mapping() {
    let (mut backend, mut session, cancel) = setup();
    let obs = capture_observation(&mut session, &mut backend, 0, &cancel).unwrap();
    let decoded = ::image::load_from_memory_with_format(&obs.png, ::image::ImageFormat::Png)
        .unwrap()
        .into_rgba8();
    // 74 * 61 / 130 rounds to 35, not 34. Top-left and bottom-right have
    // asymmetric red/blue values to expose flips or double channel swaps.
    assert_eq!(decoded.dimensions(), (61, 35));
    assert_eq!(
        (obs.meta.width_px, obs.meta.height_px),
        decoded.dimensions()
    );
    assert_eq!(decoded.get_pixel(0, 0).0, [244, 30, 10, 255]);
    assert_eq!(decoded.get_pixel(60, 34).0, [12, 30, 234, 255]);
    assert_eq!(obs.map.to_native([0, 0]), (-100, 42));
    assert_eq!(obs.map.to_native([60, 34]), (-36, 78));
    assert!(obs.regions.is_none());
}

#[test]
fn raw_geometry_race_faults_without_publication() {
    let (mut b, mut s, cancel) = setup();
    b.captured.as_mut().unwrap().input_origin.0 += 1;
    let e = capture_observation(&mut s, &mut b, 0, &cancel).unwrap_err();
    assert_eq!(e.code, codes::GEOMETRY_CHANGED);
    assert_eq!(s.state, SessionState::Faulted);
    assert!(s.current_observation.is_none());
}

#[test]
fn live_dpi_change_during_raw_capture_faults_without_publication() {
    let (mut b, mut s, cancel) = setup();
    b.change_after_capture = true;
    let e = capture_observation(&mut s, &mut b, 0, &cancel).unwrap_err();
    assert_eq!(e.code, codes::GEOMETRY_CHANGED);
    assert_eq!(s.state, SessionState::Faulted);
    assert!(s.current_observation.is_none());
}

#[test]
fn raw_provider_geometry_error_revokes_previously_valid_basis() {
    let (mut b, mut s, cancel) = setup();
    let basis = capture_observation(&mut s, &mut b, 0, &cancel)
        .unwrap()
        .meta
        .observation_id;
    b.captured = Err(BackendError::new(
        "geometry_changed",
        "display changed inside capture",
    ));
    let err = capture_observation(&mut s, &mut b, 0, &cancel).unwrap_err();
    assert_eq!(err.code, codes::GEOMETRY_CHANGED);
    assert_eq!(s.state, SessionState::Faulted);

    let mut ctx = StepContext {
        backend: &mut b,
        cancel,
        config: crate::runtime::execute::ExecutionConfig::production(),
    };
    let step = execute_step(
        &mut s,
        &mut ctx,
        "after-change",
        &basis,
        &serde_json::json!({"kind":"move", "position":[0, 0]}),
    );
    assert_eq!(step.input_outcome, InputOutcome::NotStarted);
    assert_eq!(step.error.unwrap().code, codes::SESSION_STATE);
}

#[test]
fn raw_capture_denial_does_not_retry_via_png() {
    let (mut b, mut s, cancel) = setup();
    b.captured = Err(BackendError::new(
        "screen_capture_denied",
        "mock TCC denial",
    ));
    let e = capture_observation(&mut s, &mut b, 0, &cancel).unwrap_err();
    assert_eq!(e.code, codes::PERMISSION_DENIED);
    assert!(s.current_observation.is_none());
}
