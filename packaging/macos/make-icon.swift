import AppKit

let size = 1024
let image = NSImage(size: NSSize(width: size, height: size), flipped: false) { _ in
    let tile = NSBezierPath(roundedRect: NSRect(x: 80, y: 80, width: 864, height: 864), xRadius: 198, yRadius: 198)
    NSGradient(starting: NSColor(calibratedRed: 0.19, green: 0.23, blue: 0.20, alpha: 1),
               ending: NSColor(calibratedRed: 0.06, green: 0.08, blue: 0.07, alpha: 1))?.draw(in: tile, angle: -65)
    let accent = NSColor(calibratedRed: 0.79, green: 0.95, blue: 0.61, alpha: 1)
    accent.setFill()
    let ring = NSBezierPath()
    ring.windingRule = .evenOdd
    ring.appendOval(in: NSRect(x: 275, y: 345, width: 413, height: 407))
    ring.appendOval(in: NSRect(x: 379, y: 448, width: 205, height: 201))
    ring.fill()
    NSBezierPath(roundedRect: NSRect(x: 584, y: 255, width: 104, height: 410),
                 xRadius: 35, yRadius: 35).fill()
    return true
}
let pixels = NSBitmapImageRep(data: image.tiffRepresentation!)!
try pixels.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
