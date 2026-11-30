//! Integer-only synthetic desktop content. No fonts, OS APIs, randomness or assets.
use image::{Rgba, RgbaImage};

// Original compact bitmap alphabet. Row bits are left to right, MSB first.
fn glyph(c: u8) -> [u8; 5] {
    match c {
        b'0' => [7, 5, 5, 5, 7],
        b'1' => [2, 6, 2, 2, 7],
        b'2' => [7, 1, 7, 4, 7],
        b'3' => [7, 1, 7, 1, 7],
        b'4' => [5, 5, 7, 1, 1],
        b'5' => [7, 4, 7, 1, 7],
        b'6' => [7, 4, 7, 5, 7],
        b'7' => [7, 1, 1, 1, 1],
        b'8' => [7, 5, 7, 5, 7],
        b'9' => [7, 5, 7, 1, 7],
        b'A' => [2, 5, 7, 5, 5],
        b'D' => [6, 5, 5, 5, 6],
        b'E' => [7, 4, 6, 4, 7],
        b'I' => [7, 2, 2, 2, 7],
        b'L' => [4, 4, 4, 4, 7],
        b'M' => [5, 7, 7, 5, 5],
        b'N' => [6, 5, 5, 5, 5],
        b'O' => [7, 5, 5, 5, 7],
        b'P' => [6, 5, 6, 4, 4],
        b'R' => [6, 5, 6, 5, 5],
        b'S' => [7, 4, 7, 1, 7],
        b'T' => [7, 2, 2, 2, 2],
        b'U' => [5, 5, 5, 5, 7],
        b'V' => [5, 5, 5, 5, 2],
        b'W' => [5, 5, 7, 7, 5],
        b':' => [0, 2, 0, 2, 0],
        b'.' => [0, 0, 0, 0, 2],
        _ => [0; 5],
    }
}
fn label(im: &mut RgbaImage, x: u32, y: u32, text: &str, scale: u32, rgb: [u8; 3]) {
    for (i, c) in text.bytes().enumerate() {
        for (j, row) in glyph(c).iter().enumerate() {
            for k in 0..3 {
                if row & (4 >> k) == 0 {
                    continue;
                }
                for dy in 0..scale {
                    for dx in 0..scale {
                        let px = x + (i as u32 * 4 + k) * scale + dx;
                        let py = y + j as u32 * scale + dy;
                        if px < im.width() && py < im.height() {
                            im.put_pixel(px, py, Rgba([rgb[0], rgb[1], rgb[2], 255]));
                        }
                    }
                }
            }
        }
    }
}
pub fn make(kind: &str, w: u32, h: u32) -> RgbaImage {
    let mut image = RgbaImage::from_fn(w, h, |x, y| {
        let [r, g, b] = match kind {
            "ui" if y < 52 || x < 168 => [27, 44, 66],
            "ui" if y % 72 == 0 || x % 372 == 0 => [199, 204, 215],
            "ui" if x % 372 > 304 && y % 72 > 29 && y % 72 < 50 => [96, 187, 164],
            "ui" => [248, 249, 251],
            "table" if x % 120 == 0 || y % 26 == 0 => [162, 176, 190],
            "table" if y < 26 => [66, 86, 107],
            "table" if y / 26 % 2 == 0 => [228, 238, 246],
            "table" => [252, 250, 246],
            "texture" => {
                // Multi-scale structure plus stable fine grain (not a photograph).
                let mut n = x.wrapping_mul(0x9e3779b9) ^ y.wrapping_mul(0x85ebca6b);
                n = (n ^ (n >> 16)).wrapping_mul(0x7feb352d);
                n ^= n >> 15;
                [
                    ((x / 8 + y / 11 + (n & 63)) % 256) as u8,
                    ((x / 21 ^ y / 3) + ((n >> 7) & 63)) as u8,
                    ((x * y / 2048) + ((n >> 17) & 63)) as u8,
                ]
            }
            _ => panic!("unknown fixture: {}", kind),
        };
        Rgba([r, g, b, 255])
    });
    if kind == "ui" {
        label(&mut image, 18, 20, "MAIN VIEW", 3, [251, 245, 242]);
        for y in (64..h).step_by(72) {
            label(&mut image, 16, y, "STATUS", 2, [182, 215, 230]);
            for x in (181..w).step_by(372) {
                label(&mut image, x, y, "TRENDS AND TOTALS", 2, [29, 50, 66]);
                label(&mut image, x, y + 22, "UPDATED 12:45", 2, [96, 111, 125]);
            }
        }
    } else if kind == "table" {
        for y in (0..h).step_by(26) {
            for x in (0..w).step_by(120) {
                if y == 0 {
                    label(&mut image, x + 8, 8, "TOTAL", 2, [252, 249, 245]);
                } else {
                    let v = (x / 120 * 137 + y / 26 * 73) % 100000;
                    label(
                        &mut image,
                        x + 8,
                        y + 7,
                        &format!("{v:05}.00"),
                        2,
                        [44, 55, 76],
                    );
                }
            }
        }
    }
    // Unique corners with non-symmetric RGB and alpha detect flips, channel swaps and lost alpha.
    for (x0, y0, color) in [
        (0, 0, [233, 41, 17, 255]),
        (w - 20, 0, [18, 129, 216, 255]),
        (0, h - 20, [44, 213, 79, 255]),
        (w - 20, h - 20, [133, 52, 184, 173]),
    ] {
        for y in y0..y0 + 20 {
            for x in x0..x0 + 20 {
                image.put_pixel(x, y, Rgba(color));
            }
        }
    }
    image
}
