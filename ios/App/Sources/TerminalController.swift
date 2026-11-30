import A30Kit
import Foundation
import Observation
import SwiftTerm
#if canImport(UIKit)
import UIKit
typealias PlatformColor = UIColor
typealias PlatformFont = UIFont
#else
import AppKit
typealias PlatformColor = NSColor
typealias PlatformFont = NSFont
#endif

/// Owns the terminal view and its socket, so a session survives switching tabs.
/// Keystrokes go out as binary frames, size changes as `resize` JSON, output is fed straight in.
@MainActor @Observable
final class TerminalController: NSObject {
    enum State: Equatable {
        case idle
        /// The server does not offer the terminal to this caller; `signIn` says whether signing in would.
        case gated(signIn: Bool)
        case connecting
        case live
        case ended(String)
        case failed(String)
    }

    private(set) var state: State = .idle
    @ObservationIgnored let view: TerminalView
    @ObservationIgnored private var socket: TerminalSocket?
    @ObservationIgnored private var openedAt: Date?
    @ObservationIgnored private var failed = false

    override init() {
        view = TerminalView(frame: CGRect(x: 0, y: 0, width: 400, height: 600))
        super.init()
        view.terminalDelegate = self
        view.nativeBackgroundColor = Palette.termBackground
        view.nativeForegroundColor = Palette.termForeground
        view.caretColor = Palette.accentPlatform
        #if canImport(UIKit)
        view.font = PlatformFont.monospacedSystemFont(ofSize: UIDevice.current.userInterfaceIdiom == .pad ? 13 : 11, weight: .regular)
        #else
        view.font = PlatformFont.monospacedSystemFont(ofSize: 13, weight: .regular)
        #endif
    }

    /// Ask the server whether the terminal is open to us, then connect if it is.
    func start(model: ConsoleModel) async {
        guard state != .connecting, state != .live else { return }
        state = .connecting
        await model.refreshSession()
        if let s = model.session, !s.terminal {
            state = .gated(signIn: s.signIn)
            return
        }
        connect(request: model.client.terminalRequest())
    }

    func disconnect() {
        socket?.close()
        socket = nil
        if state == .connecting || state == .live { state = .idle }
    }

    private func connect(request: URLRequest) {
        socket?.close()
        view.getTerminal().resetToInitialState()
        openedAt = nil
        failed = false
        let s = TerminalSocket(request: request) { [weak self] event in
            // Socket events arrive on a background queue; DispatchQueue.main keeps output in order.
            DispatchQueue.main.async { MainActor.assumeIsolated { self?.handle(event) } }
        }
        socket = s
        s.connect()
    }

    private func handle(_ event: TerminalSocket.Event) {
        switch event {
        case .opened:
            openedAt = .now
            state = .live
            let t = view.getTerminal()
            socket?.resize(cols: t.cols, rows: t.rows)
        case .output(let data):
            view.feed(byteArray: ArraySlice([UInt8](data)))
        case .error(let message):
            failed = true
            view.feed(text: "\r\n\u{1b}[31m\(message)\u{1b}[0m\r\n")
            state = .failed(message)
        case .closed:
            socket = nil
            view.feed(text: "\r\n\u{1b}[2m[session closed]\u{1b}[0m\r\n")
            if case .failed = state { return }
            if let openedAt {
                state = .ended("Session ended after \(Format.duration(Date.now.timeIntervalSince(openedAt))).")
            } else if state != .idle {
                state = .failed("Could not open a session.")
            }
        }
    }
}

extension TerminalController: TerminalViewDelegate {
    nonisolated func send(source: TerminalView, data: ArraySlice<UInt8>) {
        MainActor.assumeIsolated { socket?.send(Data(data)) }
    }

    nonisolated func sizeChanged(source: TerminalView, newCols: Int, newRows: Int) {
        MainActor.assumeIsolated { socket?.resize(cols: newCols, rows: newRows) }
    }

    nonisolated func setTerminalTitle(source: TerminalView, title: String) {}
    nonisolated func hostCurrentDirectoryUpdate(source: TerminalView, directory: String?) {}
    nonisolated func scrolled(source: TerminalView, position: Double) {}
    nonisolated func rangeChanged(source: TerminalView, startY: Int, endY: Int) {}

    nonisolated func clipboardCopy(source: TerminalView, content: Data) {
        guard let text = String(data: content, encoding: .utf8) else { return }
        #if canImport(UIKit)
        MainActor.assumeIsolated { UIPasteboard.general.string = text }
        #else
        MainActor.assumeIsolated {
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setString(text, forType: .string)
        }
        #endif
    }

    nonisolated func requestOpenLink(source: TerminalView, link: String, params: [String: String]) {
        guard let url = URL(string: link), ["http", "https"].contains(url.scheme ?? "") else { return }
        #if canImport(UIKit)
        MainActor.assumeIsolated { UIApplication.shared.open(url) }
        #else
        MainActor.assumeIsolated { _ = NSWorkspace.shared.open(url) }
        #endif
    }
}
