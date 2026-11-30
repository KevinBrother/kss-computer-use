//! PNG decoding, honest dimensions, bounded downscaling, and image→native
//! coordinate mapping.
//!
//! The metadata the model receives (`width_px`/`height_px`) always matches the
//! *actual decoded dimensions* of the exact PNG bytes returned in
//! `Reply.image_png`. Mapping uses the capture dimensions of the observation
//! the step is based on, never a re-measured guess.

use crate::runtime::error::{codes, ToolError};

/// Smallest image dimension we will ever produce; guards against degenerate
/// sizes that would divide by zero during coordinate mapping.
pub const MIN_IMAGE_DIM: u32 = 16;
pub use crate::backend::capture::MAX_CAPTURE_DIM;

/// Header of a decoded PNG.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct PngInfo {
    pub width: u32,
    pub height: u32,
}

fn capture_limits() -> image::io::Limits {
    let mut limits = image::io::Limits::default();
    limits.max_image_width = Some(MAX_CAPTURE_DIM);
    limits.max_image_height = Some(MAX_CAPTURE_DIM);
    limits
}

fn decode_capture(png: &[u8]) -> Result<image::DynamicImage, ToolError> {
    // Always decode the pixels, including for a frame that will pass through untouched.
    let mut reader =
        image::io::Reader::with_format(std::io::Cursor::new(png), image::ImageFormat::Png);
    reader.limits(capture_limits());
    reader.decode().map_err(|e| {
        ToolError::new(
            codes::CAPTURE_ERROR,
            format!("capture is not a decodable PNG: {e}"),
        )
    })
}

fn checked_info(img: &image::DynamicImage) -> Result<PngInfo, ToolError> {
    let (width, height) = (img.width(), img.height());
    if width == 0 || height == 0 {
        return Err(ToolError::new(
            codes::CAPTURE_ERROR,
            "capture has zero dimensions",
        ));
    }
    Ok(PngInfo { width, height })
}

/// Fully decode a bounded PNG and report its actual pixel dimensions.
pub fn decode_png(png: &[u8]) -> Result<PngInfo, ToolError> {
    checked_info(&decode_capture(png)?)
}

/// Compute the proportional target size fitting `src` within `max`, never
/// below `MIN_IMAGE_DIM` per axis, never upscaling.
pub fn fit_within(src: (u32, u32), max: (u32, u32)) -> (u32, u32) {
    let (w, h) = src;
    if w == 0 || h == 0 {
        return (MIN_IMAGE_DIM, MIN_IMAGE_DIM);
    }
    if w <= max.0 && h <= max.1 {
        return (w.max(MIN_IMAGE_DIM), h.max(MIN_IMAGE_DIM));
    }
    let s = f64::min(max.0 as f64 / w as f64, max.1 as f64 / h as f64);
    let tw = ((w as f64 * s).round() as u32).clamp(MIN_IMAGE_DIM, max.0.max(MIN_IMAGE_DIM));
    let th = ((h as f64 * s).round() as u32).clamp(MIN_IMAGE_DIM, max.1.max(MIN_IMAGE_DIM));
    (tw, th)
}

/// Downscale a captured PNG to fit within `max`, preserving aspect ratio.
/// Unscaled PNGs are fully decoded for validation, but returned byte-for-byte.
pub fn downscale(png: &[u8], max: (u32, u32)) -> Result<(Vec<u8>, PngInfo), ToolError> {
    prepare_png(decode_capture(png)?, max, Some(png))
}

/// Fit trusted backend pixels without encoding a full-size intermediate PNG.
pub(crate) fn encode_observation_rgba(
    pixels: image::RgbaImage,
    max: (u32, u32),
) -> Result<(Vec<u8>, PngInfo), ToolError> {
    crate::backend::capture::validate_rgba_size(pixels.width(), pixels.height())
        .map_err(ToolError::from)?;
    prepare_png(image::DynamicImage::ImageRgba8(pixels), max, None)
}

fn prepare_png(
    img: image::DynamicImage,
    max: (u32, u32),
    original_png: Option<&[u8]>,
) -> Result<(Vec<u8>, PngInfo), ToolError> {
    let info = checked_info(&img)?;
    let max = (max.0.max(MIN_IMAGE_DIM), max.1.max(MIN_IMAGE_DIM));
    let frame = if info.width <= max.0 && info.height <= max.1 {
        if let Some(bytes) = original_png {
            return Ok((bytes.to_vec(), info));
        }
        img
    } else {
        let (tw, th) = fit_within((info.width, info.height), max);
        let resized = img.resize_exact(tw, th, image::imageops::FilterType::Triangle);
        drop(img);
        resized
    };
    // write_to takes dimensions and pixels from this very frame. Only publish
    // metadata after encoding succeeds; verifying it does not require inflating the PNG.
    let actual = checked_info(&frame)?;
    let mut buf = std::io::Cursor::new(Vec::new());
    frame
        .write_to(&mut buf, image::ImageFormat::Png)
        .map_err(|e| ToolError::new(codes::CAPTURE_ERROR, format!("resized encode failed: {e}")))?;
    Ok((buf.into_inner(), actual))
}

/// A deterministic, pure mapping from observation-image pixels to native
/// backend input coordinates.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct CoordMap {
    pub image_width: u32,
    pub image_height: u32,
    pub input_origin: (i32, i32),
    pub input_size: (u32, u32),
}

impl CoordMap {
    pub fn new(
        image: PngInfo,
        input_origin: (i32, i32),
        input_size: (u32, u32),
    ) -> Result<Self, ToolError> {
        if image.width < MIN_IMAGE_DIM
            || image.height < MIN_IMAGE_DIM
            || input_size.0 == 0
            || input_size.1 == 0
        {
            return Err(ToolError::new(
                codes::GEOMETRY_CHANGED,
                format!(
                    "degenerate geometry: image {}x{}, input {:?}",
                    image.width, image.height, input_size
                ),
            ));
        }
        Ok(Self {
            image_width: image.width,
            image_height: image.height,
            input_origin,
            input_size,
        })
    }

    /// Map one image pixel coordinate to absolute native backend units.
    pub fn to_native(&self, pos: [i32; 2]) -> (i32, i32) {
        let sx = self.input_size.0 as f64 / self.image_width as f64;
        let sy = self.input_size.1 as f64 / self.image_height as f64;
        // With more backing pixels than native points, rounding the last
        // valid pixel can yield the exclusive far edge of the target display.
        let last_x = f64::from(self.input_size.0 - 1);
        let last_y = f64::from(self.input_size.1 - 1);
        (
            self.input_origin.0 + (pos[0] as f64 * sx).round().min(last_x) as i32,
            self.input_origin.1 + (pos[1] as f64 * sy).round().min(last_y) as i32,
        )
    }

    /// Check an image coordinate lies inside the image it claims to be on.
    pub fn contains(&self, pos: [i32; 2]) -> bool {
        pos[0] >= 0
            && pos[1] >= 0
            && (pos[0] as u32) < self.image_width
            && (pos[1] as u32) < self.image_height
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn make_png(width: u32, height: u32) -> Vec<u8> {
        let img = image::RgbaImage::from_pixel(width, height, image::Rgba([7, 8, 9, 255]));
        let mut buf = std::io::Cursor::new(Vec::new());
        img.write_to(&mut buf, image::ImageFormat::Png).unwrap();
        buf.into_inner()
    }

    #[test]
    fn decode_reports_actual_dimensions() {
        let png = make_png(320, 200);
        let info = decode_png(&png).unwrap();
        assert_eq!(
            info,
            PngInfo {
                width: 320,
                height: 200
            }
        );
    }

    #[test]
    fn decode_rejects_garbage() {
        assert!(decode_png(b"not a png").is_err());
        assert!(decode_png(&[]).is_err());
    }

    #[test]
    fn downscale_preserves_aspect_and_reports_actual_size() {
        // Aspect ratio is preserved and both axes fit inside the bound; the
        // width is rounded to the nearest whole pixel rather than forced to
        // the bound (which would distort the image).
        let png = make_png(1600, 900);
        let (bytes, info) = downscale(&png, (1366, 768)).unwrap();
        assert_eq!(info.height, 768);
        assert!(info.width <= 1366);
        let expected_w = (1600.0f64 * (768.0f64 / 900.0f64)).round() as u32; // 1365
        assert_eq!(info.width, expected_w);
        // Returned metadata must equal the decoded size of the returned bytes.
        assert_eq!(decode_png(&bytes).unwrap(), info);
    }

    #[test]
    fn downscale_keeps_small_images_unchanged() {
        let png = make_png(800, 600);
        let (bytes, info) = downscale(&png, (1366, 768)).unwrap();
        assert_eq!(
            info,
            PngInfo {
                width: 800,
                height: 600
            }
        );
        assert_eq!(bytes, png);
    }

    #[test]
    fn downscale_rejects_incomplete_pixels_even_when_ihdr_fits() {
        let png = make_png(64, 32);
        let idat = png.windows(4).position(|chunk| chunk == b"IDAT").unwrap();
        // A real IHDR and the start of IDAT, but not a complete pixel stream.
        let truncated = &png[..idat + 5];
        for max in [(64, 32), (32, 16)] {
            assert_eq!(
                downscale(truncated, max).unwrap_err().code,
                codes::CAPTURE_ERROR
            );
        }
        assert_eq!(
            decode_png(truncated).unwrap_err().code,
            codes::CAPTURE_ERROR
        );
    }

    #[test]
    fn downscale_rejects_oversized_source_before_resizing() {
        for (w, h) in [(MAX_CAPTURE_DIM + 1, 1), (1, MAX_CAPTURE_DIM + 1)] {
            let png = make_png(w, h);
            assert_eq!(
                downscale(&png, (16, 16)).unwrap_err().code,
                codes::CAPTURE_ERROR
            );
        }
    }

    #[test]
    fn scaled_png_preserves_sixteen_bit_color_and_alpha() {
        let pixel = image::Rgba([0x1234u16, 0xabcd, 0x3456, 0x789a]);
        let img = image::ImageBuffer::from_pixel(64, 32, pixel);
        let mut png = std::io::Cursor::new(Vec::new());
        img.write_to(&mut png, image::ImageFormat::Png).unwrap();
        let (bytes, info) = downscale(png.get_ref(), (32, 16)).unwrap();
        let decoded = image::load_from_memory(&bytes).unwrap();
        let output = decoded.as_rgba16().expect("RGBA16, not converted to RGBA8");
        assert_eq!(output.dimensions(), (32, 16));
        assert_eq!(output.dimensions(), (info.width, info.height));
        assert!(output.pixels().all(|p| p == &pixel));
    }

    #[test]
    fn two_to_one_triangle_blends_color_and_alpha_at_the_edge() {
        let pixels = image::RgbaImage::from_fn(64, 32, |x, _| {
            if x < 32 {
                image::Rgba([8, 16, 24, 32])
            } else {
                image::Rgba([248, 144, 104, 224])
            }
        });
        let (bytes, _) = encode_observation_rgba(pixels, (32, 16)).unwrap();
        let decoded = image::load_from_memory(&bytes).unwrap().into_rgba8();
        // 2:1 Triangle weights are [1, 3, 3, 1]/8. Across this step the two
        // neighbouring output pixels contain 1/8 and 7/8 of the right color.
        assert_eq!(decoded.get_pixel(15, 8).0, [38, 32, 34, 56]);
        assert_eq!(decoded.get_pixel(16, 8).0, [218, 128, 94, 200]);
    }

    #[test]
    fn owned_rgba_matches_png_observation_for_resized_and_unscaled_frames() {
        let pixels = image::RgbaImage::from_fn(77, 45, |x, y| {
            image::Rgba([x as u8, (255 - y) as u8, (x ^ y) as u8, (x + y) as u8])
        });
        let mut png = std::io::Cursor::new(Vec::new());
        pixels.write_to(&mut png, image::ImageFormat::Png).unwrap();
        for (max, expected) in [((100, 100), (77, 45)), ((40, 40), (40, 23))] {
            let (bytes, info) = encode_observation_rgba(pixels.clone(), max).unwrap();
            let raw = image::load_from_memory(&bytes).unwrap().into_rgba8();
            assert_eq!(raw.dimensions(), expected);
            assert_eq!((info.width, info.height), expected);
            let (legacy, _) = downscale(png.get_ref(), max).unwrap();
            assert_eq!(raw, image::load_from_memory(&legacy).unwrap().into_rgba8());
        }
    }

    #[test]
    fn owned_rgba_rejects_invalid_source_before_resizing() {
        for (w, h) in [
            (0, 16),
            (16, 0),
            (MAX_CAPTURE_DIM + 1, 16),
            (16, MAX_CAPTURE_DIM + 1),
        ] {
            assert_eq!(
                encode_observation_rgba(image::RgbaImage::new(w, h), (16, 16))
                    .unwrap_err()
                    .code,
                codes::CAPTURE_ERROR
            );
        }
    }

    #[test]
    fn fit_never_produces_zero() {
        assert_eq!(fit_within((16384, 1), (1366, 768)), (1366, MIN_IMAGE_DIM));
        let (w, h) = fit_within((1, 16384), (1366, 768));
        assert_eq!((w, h), (MIN_IMAGE_DIM, 768));
    }

    #[test]
    fn coordinate_mapping_uses_capture_dimensions() {
        // Image is the downscaled 1366x768; native space is 3008x1692 at
        // origin (10, 20).
        let map = CoordMap::new(
            PngInfo {
                width: 1366,
                height: 768,
            },
            (10, 20),
            (3008, 1692),
        )
        .unwrap();
        let (x, y) = map.to_native([0, 0]);
        assert_eq!((x, y), (10, 20));
        let (x, y) = map.to_native([1365, 767]);
        // Near the far edge: within native space, offset from origin.
        assert!(x > 10 && x <= 10 + 3008);
        assert!(y > 20 && y <= 20 + 1692);
        // Center maps proportionally.
        let (cx, cy) = map.to_native([683, 384]);
        assert!((cx - (10 + 3008 / 2)).abs() <= 2);
        assert!((cy - (20 + 1692 / 2)).abs() <= 2);
    }

    #[test]
    fn degenerate_geometry_rejected() {
        assert!(CoordMap::new(
            PngInfo {
                width: 0,
                height: 10
            },
            (0, 0),
            (100, 100)
        )
        .is_err());
        assert!(CoordMap::new(
            PngInfo {
                width: 100,
                height: 100
            },
            (0, 0),
            (0, 100)
        )
        .is_err());
    }
}
