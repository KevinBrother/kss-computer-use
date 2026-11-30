//! Compiled as a release example in an isolated source snapshot by run.py.
#![allow(unexpected_cfgs)]
mod pixels;
use image::{DynamicImage, ImageFormat, RgbaImage};
use kss_computer_use::{
    backend::{Backend, BackendError, Capture, Geometry, InputEvent},
    runtime::Runtime,
};
use serde_json::{json, Value};
use std::{
    cell::RefCell,
    rc::Rc,
    sync::{atomic::AtomicBool, Arc},
    time::Instant,
};

type Frame = Rc<RefCell<Option<RgbaImage>>>;
struct Fixture {
    frame: Frame,
    geometry: Geometry,
}
impl Backend for Fixture {
    fn platform(&self) -> &'static str {
        "synthetic"
    }
    fn geometry(&mut self) -> Result<Geometry, BackendError> {
        Ok(self.geometry.clone())
    }
    #[cfg(fixture_raw)]
    fn capture_primary_rgba(
        &mut self,
    ) -> Result<Option<kss_computer_use::backend::RawCapture>, BackendError> {
        Ok(Some(kss_computer_use::backend::RawCapture {
            pixels: self.frame.borrow_mut().take().unwrap(),
            geometry: self.geometry.clone(),
        }))
    }
    fn capture(&mut self) -> Result<Capture, BackendError> {
        assert!(
            !cfg!(fixture_raw),
            "after must use the product raw-capture seam"
        );
        let pixels = self.frame.borrow_mut().take().unwrap();
        let (png, width, height) = kss_computer_use::backend::encode_png(
            pixels.width(),
            pixels.height(),
            pixels.into_raw(),
        )?;
        Ok(Capture {
            png,
            width,
            height,
            geometry: self.geometry.clone(),
        })
    }
    fn inject(&mut self, _: &InputEvent) -> Result<(), BackendError> {
        unreachable!("no input")
    }
    fn release_all(&mut self) -> Result<(), BackendError> {
        Ok(())
    }
}
fn fnv64(bytes: &[u8]) -> String {
    format!(
        "{:016x}",
        bytes
            .iter()
            .fold(0xcbf29ce484222325u64, |h, b| (h ^ u64::from(*b))
                .wrapping_mul(0x100000001b3))
    )
}
fn bench(kind: &str, input: (u32, u32), output: (u32, u32), warm: usize, samples: usize) -> Value {
    let (w, h) = input;
    let source = pixels::make(kind, w, h);
    let expected = if input == output {
        source.clone()
    } else {
        DynamicImage::ImageRgba8(source.clone())
            .resize_exact(output.0, output.1, image::imageops::FilterType::Triangle)
            .into_rgba8()
    };
    let geometry = Geometry {
        surface_id: "fixture:primary".into(),
        version: "fixture:v1".into(),
        input_origin: (0, 0),
        input_size: (w / 2, h / 2),
    };
    let slot = Frame::default();
    let mut runtime = Runtime::new(
        Box::new(Fixture {
            frame: slot.clone(),
            geometry,
        }),
        Arc::new(AtomicBool::new(false)),
    );
    let opened = runtime.call("computer_open", json!({}));
    assert!(!opened.is_error, "{}", opened.data);
    let mut elapsed = Vec::new();
    let mut size = 0;
    let mut prev = None;
    for i in 0..warm + samples {
        // Native acquisition and producing the owned RGBA buffer are OUTSIDE timing in both arms.
        *slot.borrow_mut() = Some(source.clone());
        let args = json!({"session_id":opened.data["session_id"], "wait_ms":0});
        let start = Instant::now();
        let reply = runtime.call("computer_observe", args);
        let ns = start.elapsed().as_nanos() as u64;
        assert!(!reply.is_error, "{}", reply.data);
        let d = reply.data;
        assert_eq!(d["surface_id"], "fixture:primary");
        assert_eq!(d["geometry_version"], "fixture:v1");
        assert_eq!(d["session_id"], opened.data["session_id"]);
        assert_eq!(d["input_sequence"], 0);
        let id = d["observation_id"].as_str().unwrap().to_owned();
        assert_ne!(prev.as_ref(), Some(&id));
        prev = Some(id);
        assert_eq!(d["image"]["mime_type"], "image/png");
        for dims in [&d, &d["image"]] {
            assert_eq!(dims["width_px"], output.0);
            assert_eq!(dims["height_px"], output.1);
        }
        let png = reply.image_png.unwrap();
        size = png.len();
        let decoded = image::load_from_memory_with_format(&png, ImageFormat::Png)
            .unwrap()
            .into_rgba8();
        assert_eq!(decoded.dimensions(), output);
        assert!(
            decoded.as_raw() == expected.as_raw(),
            "RGBA difference on {kind} {w}x{h} iter {i}"
        );
        if i >= warm {
            elapsed.push(ns);
        }
    }
    let mut sorted = elapsed.clone();
    sorted.sort_unstable();
    let percentile = |p: usize| sorted[(samples * p).div_ceil(100) - 1] as f64 / 1e6;
    json!({"kind":kind,"source_px":input,"observation_px":output,"source_rgba_fnv64":fnv64(source.as_raw()),"observation_rgba_fnv64":fnv64(expected.as_raw()),"png_bytes_last":size,"all_rgba_channels_exact":true,"samples_ns":elapsed,"p50_ms":percentile(50),"p95_ms":percentile(95)})
}
fn main() {
    let args: Vec<_> = std::env::args().collect();
    let warm = args[1].parse().unwrap();
    let samples = args[2].parse().unwrap();
    assert!(samples > 0);
    let mut cases = Vec::new();
    for (src, dst) in [
        ((800, 600), (800, 600)),
        ((1920, 1080), (1365, 768)),
        ((3024, 1964), (1183, 768)),
    ] {
        for kind in ["ui", "texture", "table"] {
            cases.push(bench(kind, src, dst, warm, samples));
        }
    }
    println!(
        "{}",
        json!({"backend":if cfg!(fixture_raw){"raw"}else{"png"},"max_px":[1366,768],"warmups_per_case":warm,"measured_per_case":samples,"cases":cases})
    );
}
