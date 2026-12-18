// On-device text recognition for Qpilot using Apple's Vision framework.
// Reads one image path, prints JSON lines to stdout. Nothing leaves the machine.
// Boxes are normalised to the image with a top-left origin: [x, y, width, height].
import Foundation
import Vision
import ImageIO

struct Line: Encodable {
    let text: String
    let confidence: Float
    let box: [Double]
}

struct Output: Encodable {
    let width: Int
    let height: Int
    let lines: [Line]
}

func fail(_ message: String) -> Never {
    FileHandle.standardError.write((message + "\n").data(using: .utf8)!)
    exit(2)
}

let args = CommandLine.arguments
guard args.count >= 2 else { fail("usage: ocr_vision IMAGE [fast]") }
let url = URL(fileURLWithPath: args[1])
guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
      let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { fail("unreadable image") }

let request = VNRecognizeTextRequest()
request.recognitionLevel = (args.count > 2 && args[2] == "fast") ? .fast : .accurate
request.usesLanguageCorrection = false
request.minimumTextHeight = 0.008

let handler = VNImageRequestHandler(cgImage: image, options: [:])
do { try handler.perform([request]) } catch { fail("vision failed: \(error)") }

var lines: [Line] = []
for observation in request.results ?? [] {
    guard let best = observation.topCandidates(1).first else { continue }
    let b = observation.boundingBox
    lines.append(Line(text: best.string, confidence: best.confidence,
                      box: [b.minX, 1.0 - b.maxY, b.width, b.height]))
}
let encoder = JSONEncoder()
let data = try! encoder.encode(Output(width: image.width, height: image.height, lines: lines))
FileHandle.standardOutput.write(data)
