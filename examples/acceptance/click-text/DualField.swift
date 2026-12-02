// Synthetic AppKit dual-field fixture. No network, no submit.
// Build: swiftc -O DualField.swift -o /tmp/DualField   Run: /tmp/DualField
// SIGUSR1 = reset (new token, clear fields, focus GUARD); SIGTERM = quit (own pid only).
import AppKit

// Observe only our own window and the target control's actual left-down handler.
final class FixtureWindow: NSWindow {
    var refresh: (() -> Void)?
    override func sendEvent(_ event: NSEvent) { super.sendEvent(event); refresh?() }
    @discardableResult override func makeFirstResponder(_ responder: NSResponder?) -> Bool {
        let result = super.makeFirstResponder(responder); refresh?(); return result
    }
}
final class TargetField: NSTextField {
    var onDown: (() -> Void)?
    override func mouseDown(with event: NSEvent) {
        onDown?()
        if !refusesFirstResponder { super.mouseDown(with: event) }
    }
}
func swatch(_ hex: Int) -> NSColor {
    NSColor(srgbRed: CGFloat(hex >> 16) / 255, green: CGFloat((hex >> 8) & 255) / 255,
            blue: CGFloat(hex & 255) / 255, alpha: 1)
}
final class App: NSObject, NSApplicationDelegate, NSTextFieldDelegate, NSWindowDelegate {
    var win: FixtureWindow!
    let guardField = NSTextField(), targetField = TargetField()
    let tokenLabel = NSTextField(labelWithString: ""), status = NSTextField(labelWithString: "")
    var guardTouched = false
    var token = "", first = "PENDING", targetDown = false
    let evidence = NSTextField(labelWithString: "")
    var bits: [NSView] = []
    let refuse = ProcessInfo.processInfo.environment["DUAL_FIELD_MODE"] == "no-focus"
    func box(_ frame: NSRect, _ color: Int) -> NSView {
        let view = NSView(frame: frame); view.wantsLayer = true
        view.layer?.backgroundColor = swatch(color).cgColor
        win.contentView!.addSubview(view); return view
    }
    var sigSources: [DispatchSourceSignal] = []

    func label(_ s: String, _ c: NSColor, _ f: NSRect) -> NSTextField {
        let l = NSTextField(labelWithString: s); l.font = .boldSystemFont(ofSize: 22); l.textColor = c; l.frame = f; return l
    }
    func applicationDidFinishLaunching(_ n: Notification) {
        // NSScreen.main follows the key window; our capture is on the CG primary display.
        let primaryID = CGMainDisplayID()
        guard let primary = NSScreen.screens.first(where: {
            ($0.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber)?.uint32Value == primaryID
        }) else {
            fputs("Cannot map the primary display; fixture not shown.\n", stderr); exit(2)
        }
        win = FixtureWindow(contentRect: NSRect(x: 0, y: 0, width: 900, height: 360), styleMask: [.titled, .closable],
                       backing: .buffered, defer: false, screen: primary)
        let available = primary.visibleFrame, size = win.frame.size // include the title bar
        let frame = NSRect(x: available.midX - size.width / 2, y: available.midY - size.height / 2,
                           width: size.width, height: size.height)
        guard available.contains(frame) else {
            fputs("Primary display cannot fit the complete fixture; fixture not shown.\n", stderr); exit(2)
        }
        win.setFrame(frame, display: false)
        win.title = "Dual field fixture (synthetic)"
        let v = win.contentView!
        let hint = NSTextField(labelWithString: "Type this word into the TARGET box:"); hint.font = .systemFont(ofSize: 20)
        hint.frame = NSRect(x: 30, y: 300, width: 600, height: 28); v.addSubview(hint)
        tokenLabel.font = .monospacedSystemFont(ofSize: 40, weight: .bold); tokenLabel.drawsBackground = true
        tokenLabel.backgroundColor = NSColor(calibratedRed: 1, green: 0.95, blue: 0.7, alpha: 1)
        tokenLabel.frame = NSRect(x: 30, y: 240, width: 300, height: 52); v.addSubview(tokenLabel)
        v.addSubview(label("GUARD (keep empty, do not type here)", .systemBlue, NSRect(x: 30, y: 190, width: 400, height: 28)))
        v.addSubview(label("TARGET (type the word here)", .systemRed, NSRect(x: 470, y: 190, width: 400, height: 28)))
        for (f, x) in [(guardField, 30.0), (targetField, 470.0)] {
            f.frame = NSRect(x: x, y: 130, width: 400, height: 48); f.font = .monospacedSystemFont(ofSize: 26, weight: .regular)
            f.delegate = self; f.isBordered = true; f.isBezeled = true; f.bezelStyle = .squareBezel; v.addSubview(f)
        }
        status.font = .monospacedSystemFont(ofSize: 16, weight: .regular); status.frame = NSRect(x: 30, y: 60, width: 840, height: 24)
        v.addSubview(status)
        evidence.font = status.font; evidence.frame = NSRect(x: 30, y: 36, width: 840, height: 24); v.addSubview(evidence)
        _ = box(NSRect(x: 213, y: 90, width: 34, height: 34), 0x9135ba)
        _ = box(NSRect(x: 653, y: 90, width: 34, height: 34), 0x00a9b8)
        for i in 0..<12 { bits.append(box(NSRect(x: 30+i*24, y: 10, width: 18, height: 18), 0x545862)) }
        win.delegate = self; win.acceptsMouseMovedEvents = true
        targetField.refusesFirstResponder = refuse
        targetField.onDown = { [weak self] in self?.targetDown = true }
        win.refresh = { [weak self] in self?.update() }
        reset()
        win.makeKeyAndOrderFront(nil); NSApp.activate(ignoringOtherApps: true)
        for (sig, h) in [(SIGUSR1, { self.reset() }), (SIGTERM, { NSApp.terminate(nil) })] as [(Int32, () -> Void)] {
            signal(sig, SIG_IGN); let s = DispatchSource.makeSignalSource(signal: sig, queue: .main)
            s.setEventHandler(handler: h); s.resume(); sigSources.append(s)
        }
    }
    func reset() {
        let abc = Array("BCDFGHJKLMNPQRSTVWXZ")
        token = String((0..<4).map { _ in abc.randomElement()! }) + "-" + String(Int.random(in: 1000...9999))
        if let word = ProcessInfo.processInfo.environment["DUAL_FIELD_WORD"], word.utf8.count == 9,
           word.range(of: "^[BCDFGHJKLMNPQRSTVWXZ]{4}-[1-9][0-9]{3}$", options: .regularExpression) != nil { token = word }
        tokenLabel.stringValue = " " + token + " "
        win.makeFirstResponder(nil)
        guardField.stringValue = ""; targetField.stringValue = ""
        guardTouched = false; targetDown = false; first = "PENDING"
        win.makeFirstResponder(guardField); update()
    }
    func controlTextDidChange(_ n: Notification) {
        let source = n.object as? NSTextField
        if source === guardField { guardTouched = true }
        if source !== targetField || !focused(targetField) { first = "FAIL" }
        else if first == "PENDING" { first = targetField.stringValue.first == token.first ? "OK" : "FAIL" }
        update()
    }
    func focused(_ f: NSTextField) -> Bool {
        guard win.isKeyWindow, let r = win.firstResponder else { return false }
        return r === f || f.currentEditor() === r
    }
    func windowDidBecomeKey(_ n: Notification) { update() }
    func windowDidResignKey(_ n: Notification) { update() }
    func update() {
        let t = targetField.stringValue, g = guardField.stringValue
        status.stringValue = "guard_chars=\(g.count)  target_chars=\(t.count)  target_match=\(t == token)  guard_clean=\(!guardTouched && g.isEmpty)"
        let p = win.mouseLocationOutsideOfEventStream
        let pg = guardField.bounds.contains(guardField.convert(p, from: nil))
        let pt = targetField.bounds.contains(targetField.convert(p, from: nil))
        let fg = focused(guardField), ft = focused(targetField)
        evidence.stringValue = "focus=\(fg ? "GUARD" : ft ? "TARGET" : "OTHER")  pointer=\(pg ? "GUARD" : pt ? "TARGET" : "OTHER")  first=\(first)  target_down=\(targetDown)  mode=\(refuse ? "no-focus" : "normal")"
        let flags = [fg, ft, pg, pt, first == "OK", first == "FAIL", !guardTouched && g.isEmpty, t == token, g.isEmpty, t.isEmpty, targetDown]
        for (i, bit) in bits.enumerated() { bit.layer?.backgroundColor = swatch(i == 0 ? 0xeb812e : flags[i-1] ? 0x32b74e : 0x545862).cgColor }
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ a: NSApplication) -> Bool { true }
}
let app = NSApplication.shared; let d = App(); app.delegate = d; app.setActivationPolicy(.regular); app.run()
