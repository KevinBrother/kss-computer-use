// Test image only: draw into memory, never open a window or capture a display.
import CoreGraphics
import CoreText
import Foundation
import ImageIO

let width = 1000, height = 600
let ctx = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8,
                    bytesPerRow: width * 4, space: CGColorSpaceCreateDeviceRGB(),
                    bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
ctx.setFillColor(gray: 1, alpha: 1)
ctx.fill(CGRect(x: 0, y: 0, width: width, height: height))
let font = CTFontCreateWithName("PingFangSC-Regular" as CFString, 40, nil)
func label(_ text: String, _ x: Int, _ baseline: Int) {
    let attrs = [NSAttributedString.Key(kCTFontAttributeName as String): font]
    let line = CTLineCreateWithAttributedString(NSAttributedString(string: text, attributes: attrs))
    ctx.textPosition = CGPoint(x: x, y: baseline)
    CTLineDraw(line, ctx)
}
label("Ready Now", 40, 520)
label("Duplicate", 300, 420)
label("Private Sentinel", 40, 300)
label("Duplicate", 300, 180)
label("上传视频", 680, 60)
let bytes = NSMutableData()
let dest = CGImageDestinationCreateWithData(bytes, "public.png" as CFString, 1, nil)!
CGImageDestinationAddImage(dest, ctx.makeImage()!, nil)
precondition(CGImageDestinationFinalize(dest))
FileHandle.standardOutput.write(bytes as Data)
