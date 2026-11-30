// Standalone host-side helper. No desktop session, display capture, input or network APIs.
import Foundation
#if os(macOS)
import CoreGraphics
import ImageIO
import Vision
import zlib
#endif

enum Failure: String, Error {
    case expectations = "invalid_expectations", input = "input_limit", read = "stdin_failed"
    case png = "invalid_png", pngType = "unsupported_png"
    case platform = "unsupported_platform", language = "unsupported_language", vision = "ocr_failed"
}

#if os(macOS)
func normalize(_ text: String) -> String {
    text.precomposedStringWithCanonicalMapping
        .folding(options: [.widthInsensitive, .caseInsensitive], locale: Locale(identifier: "en_US_POSIX"))
        .split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
}

func expectations() throws -> [String] {
    let args = CommandLine.arguments.dropFirst()
    guard (1...16).contains(args.count) else { throw Failure.expectations }
    return try args.reduce(into: []) { keys, arg in
        guard arg.utf8.count <= 256, arg.count <= 64,
              arg.rangeOfCharacter(from: .controlCharacters) == nil else { throw Failure.expectations }
        let key = normalize(arg)
        guard !key.isEmpty, !keys.contains(key) else { throw Failure.expectations }
        keys.append(key)
    }
}

func readFrame() throws -> Data {
    let limit = 16 * 1024 * 1024
    var frame = Data()
    while true {
        let next: Data?
        do { next = try FileHandle.standardInput.read(upToCount: min(65536, limit + 1 - frame.count)) }
        catch { throw Failure.read }
        guard let chunk = next, !chunk.isEmpty else { return frame }
        guard frame.count + chunk.count <= limit else { throw Failure.input }
        frame.append(chunk)
    }
}

// Preflight before ImageIO: dimensions, framing, CRC, one image. Do not pass
// optional text/ICC/EXIF blobs to the decoder: only the raw PNG pixels matter.
func decode(_ data: Data) throws -> CGImage {
    let signature: [UInt8] = [137, 80, 78, 71, 13, 10, 26, 10]
    guard data.starts(with: signature) else { throw Failure.png }
    var raster = Data(signature), width = 0, height = 0
    try data.withUnsafeBytes { (bytes: UnsafeRawBufferPointer) in
        let base = bytes.bindMemory(to: UInt8.self).baseAddress!
        func u32(_ i: Int) -> Int {
            (Int(base[i]) << 24) | (Int(base[i+1]) << 16) | (Int(base[i+2]) << 8) | Int(base[i+3])
        }
        var i = 8, chunks = 0, seenData = false, seenEnd = false
        while data.count - i >= 12 {
            chunks += 1
            guard chunks <= 16384 else { throw Failure.input }
            let length = u32(i), kind = u32(i + 4)
            guard length <= data.count - i - 12 else { throw Failure.png }
            let end = i + length + 12
            guard crc32(0, base + i + 4, UInt32(length + 4)) == u32(end - 4) else { throw Failure.png }
            if i == 8 && kind != 0x49484452 { throw Failure.png }
            var keep = true
            switch kind {
            case 0x49484452: // IHDR
                guard i == 8, length == 13 else { throw Failure.png }
                width = u32(i + 8); height = u32(i + 12)
                guard width > 0, height > 0 else { throw Failure.png }
                guard width <= 8192, height <= 8192, width * height <= 16_777_216 else { throw Failure.input }
            case 0x6163544c, 0x6663544c, 0x66644154: throw Failure.pngType // APNG
            case 0x49444154: seenData = true // IDAT
            case 0x49454e44: // IEND
                guard seenData, length == 0, end == data.count else { throw Failure.png }
                seenEnd = true
            case 0x504c5445, 0x74524e53: break // PLTE, tRNS
            default:
                guard base[i + 4] & 0x20 != 0 else { throw Failure.pngType } // unknown critical chunk
                keep = false
            }
            if keep { raster.append(base + i, count: end - i) }
            i = end
        }
        guard seenEnd else { throw Failure.png }
    }
    let options = [kCGImageSourceShouldCacheImmediately: true] as CFDictionary
    guard let source = CGImageSourceCreateWithData(raster as CFData, nil), CGImageSourceGetCount(source) == 1,
          let image = CGImageSourceCreateImageAtIndex(source, 0, options),
          CGImageSourceGetStatusAtIndex(source, 0) == .statusComplete,
          image.width == width, image.height == height else { throw Failure.png }
    return image
}

struct Match: Encodable {
    let index: Int
    var matched = false
    var ambiguous = false
    var box: [Int]?
}
struct Report: Encodable { let status = "ok"; let matches: [Match] }

// Vision uses a normalized lower-left origin; the host gets a clipped,
// integer, half-open [x,y,width,height] hint in the ORIGINAL top-left PNG.
func pixelBox(_ rect: CGRect, width: Int, height: Int) -> [Int]? {
    guard [rect.minX, rect.maxX, rect.minY, rect.maxY].allSatisfy({ $0.isFinite }) else { return nil }
    let r = CGRect(x: 0, y: 0, width: 1, height: 1).intersection(rect)
    guard !r.isNull, !r.isEmpty else { return nil }
    let x = Int(floor(r.minX * CGFloat(width))), right = Int(ceil(r.maxX * CGFloat(width)))
    let y = Int(floor((1 - r.maxY) * CGFloat(height))), bottom = Int(ceil((1 - r.minY) * CGFloat(height)))
    return [x, y, right - x, bottom - y]
}

@available(macOS 13, *)
func check() throws -> Report {
    let keys = try expectations()
    let image = try decode(readFrame())
    let request = VNRecognizeTextRequest()
    request.revision = VNRecognizeTextRequestRevision3
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = false
    let languages = ["zh-Hans", "en-US"]
    guard Set(languages).isSubset(of: try request.supportedRecognitionLanguages()) else { throw Failure.language }
    request.recognitionLanguages = languages
    try VNImageRequestHandler(cgImage: image, orientation: .up).perform([request])
    guard let observations = request.results else { throw Failure.vision }
    var matches = keys.indices.map { Match(index: $0) }
    for observation in observations {
        guard let best = observation.topCandidates(1).first,
              let i = keys.firstIndex(of: normalize(best.string)) else { continue }
        if matches[i].matched {
            matches[i].ambiguous = true; matches[i].box = nil
        } else {
            matches[i].matched = true
            matches[i].box = pixelBox(observation.boundingBox, width: image.width, height: image.height)
        }
    }
    return Report(matches: matches)
}
#endif

do {
    #if os(macOS)
    guard #available(macOS 13, *) else { throw Failure.platform }
    FileHandle.standardOutput.write(try JSONEncoder().encode(check()))
    print("")
    #else
    throw Failure.platform
    #endif
} catch {
    // Framework errors and arbitrary OCR strings are intentionally never serialized.
    let failure = (error as? Failure) ?? .vision
    print("{\"status\":\"error\",\"code\":\"\(failure.rawValue)\"}")
    exit(1)
}
