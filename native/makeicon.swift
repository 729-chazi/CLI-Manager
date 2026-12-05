import AppKit

// Draws the CLI Manager app icon: a blue-to-purple squircle with a terminal prompt.
func makeIcon(size: CGFloat) -> Data {
    let pixels = Int(size)
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil,
                                pixelsWide: pixels, pixelsHigh: pixels,
                                bitsPerSample: 8, samplesPerPixel: 4,
                                hasAlpha: true, isPlanar: false,
                                colorSpaceName: .calibratedRGB,
                                bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)!

    let unit = size / 1024.0
    func p(_ x: CGFloat, _ y: CGFloat) -> CGPoint { CGPoint(x: x * unit, y: y * unit) }

    // squircle body
    let inset = 56 * unit
    let body = NSRect(x: inset, y: inset,
                      width: size - inset * 2, height: size - inset * 2)
    let squircle = NSBezierPath(roundedRect: body, xRadius: 231 * unit, yRadius: 231 * unit)

    NSGraphicsContext.current?.saveGraphicsState()
    squircle.addClip()
    let gradient = NSGradient(colors: [
        NSColor(srgbRed: 0.38, green: 0.62, blue: 1.00, alpha: 1.0),
        NSColor(srgbRed: 0.30, green: 0.45, blue: 0.98, alpha: 1.0),
        NSColor(srgbRed: 0.64, green: 0.44, blue: 0.97, alpha: 1.0),
    ])
    gradient?.draw(in: body, angle: -52)

    // top-left sheen
    let sheen = NSGradient(colors: [
        NSColor(white: 1.0, alpha: 0.34),
        NSColor(white: 1.0, alpha: 0.0),
    ])
    sheen?.draw(in: NSRect(x: body.minX, y: body.midY, width: body.width, height: body.height / 2),
                angle: -90)
    NSGraphicsContext.current?.restoreGraphicsState()

    // hairline edge
    squircle.lineWidth = 2.5 * unit
    NSColor(white: 1.0, alpha: 0.22).setStroke()
    squircle.stroke()

    // terminal prompt: chevron with the cursor resting on its baseline
    let glyph = NSBezierPath()
    glyph.lineWidth = 74 * unit
    glyph.lineCapStyle = .round
    glyph.lineJoinStyle = .round
    glyph.move(to: p(336, 379))
    glyph.line(to: p(481, 512))
    glyph.line(to: p(336, 645))
    glyph.move(to: p(536, 379))
    glyph.line(to: p(692, 379))
    NSColor.white.setStroke()
    glyph.stroke()

    NSGraphicsContext.restoreGraphicsState()

    return rep.representation(using: .png, properties: [:])!
}

let iconset = URL(fileURLWithPath: CommandLine.arguments[1])
try? FileManager.default.createDirectory(at: iconset, withIntermediateDirectories: true)

let variants: [(String, Int)] = [
    ("icon_16x16", 16), ("icon_16x16@2x", 32),
    ("icon_32x32", 32), ("icon_32x32@2x", 64),
    ("icon_128x128", 128), ("icon_128x128@2x", 256),
    ("icon_256x256", 256), ("icon_256x256@2x", 512),
    ("icon_512x512", 512), ("icon_512x512@2x", 1024),
]

for (name, px) in variants {
    let data = makeIcon(size: CGFloat(px))
    let out = iconset.appendingPathComponent(name + ".png")
    try? data.write(to: out)
}
print("iconset written")
