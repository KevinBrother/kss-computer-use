// Synthetic AppKit dual-field fixture. No network, no submit.
// Build: swiftc -O DualField.swift -o /tmp/DualField   Run: /tmp/DualField
// SIGUSR1 = reset (new token, clear fields, focus GUARD); SIGTERM = quit (own pid only).
import AppKit

final class App: NSObject, NSApplicationDelegate, NSTextFieldDelegate {
    var win: NSWindow!
    let guardField = NSTextField(), targetField = NSTextField()
    let tokenLabel = NSTextField(labelWithString: ""), status = NSTextField(labelWithString: "")
    var guardTouched = false
    var token = ""
    var sigSources: [DispatchSourceSignal] = []

    func label(_ s: String, _ c: NSColor, _ f: NSRect) -> NSTextField {
        let l = NSTextField(labelWithString: s); l.font = .boldSystemFont(ofSize: 22); l.textColor = c; l.frame = f; return l
    }
    func applicationDidFinishLaunching(_ n: Notification) {
        win = NSWindow(contentRect: NSRect(x: 200, y: 200, width: 900, height: 360), styleMask: [.titled, .closable],
                       backing: .buffered, defer: false)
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
        tokenLabel.stringValue = " " + token + " "
        guardField.stringValue = ""; targetField.stringValue = ""
        guardTouched = false
        win.makeFirstResponder(guardField); update()
    }
    func controlTextDidChange(_ n: Notification) {
        if (n.object as? NSTextField) === guardField { guardTouched = true }
        update()
    }
    func update() {
        let t = targetField.stringValue, g = guardField.stringValue
        status.stringValue = "guard_chars=\(g.count)  target_chars=\(t.count)  target_match=\(t == token)  guard_clean=\(!guardTouched && g.isEmpty)"
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ a: NSApplication) -> Bool { true }
}
let app = NSApplication.shared; let d = App(); app.delegate = d; app.setActivationPolicy(.regular); app.run()
