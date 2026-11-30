import Foundation

/// The frames `/api/term` speaks: keystrokes and output as binary, control as JSON text.
public enum TerminalFrames {
    public static func resize(cols: Int, rows: Int) -> String {
        #"{"type":"resize","cols":\#(cols),"rows":\#(rows)}"#
    }

    /// The message of a `{"type":"error","error":...}` frame; nil for any other text frame.
    public static func error(in text: String) -> String? {
        guard let obj = try? JSONSerialization.jsonObject(with: Data(text.utf8)) as? [String: Any],
              obj["type"] as? String == "error" else { return nil }
        return obj["error"] as? String ?? "Terminal error"
    }
}

/// One terminal session: a WebSocket to `/api/term`, which the server relays to a fresh PTY on the box
/// and deletes when the socket closes. Events arrive on a background queue.
public final class TerminalSocket: NSObject, URLSessionWebSocketDelegate, @unchecked Sendable {
    public enum Event: Sendable, Equatable {
        case opened
        case output(Data)
        case error(String)
        case closed
    }

    private let request: URLRequest
    private let handler: @Sendable (Event) -> Void
    private let lock = NSLock()
    private var session: URLSession?
    private var task: URLSessionWebSocketTask?
    private var finished = false

    public init(request: URLRequest, handler: @escaping @Sendable (Event) -> Void) {
        self.request = request
        self.handler = handler
    }

    public func connect() {
        let s = URLSession(configuration: .default, delegate: self, delegateQueue: nil)
        let t = s.webSocketTask(with: request)
        t.maximumMessageSize = 4 << 20
        lock.withLock { session = s; task = t }
        t.resume()
        receive(t)
    }

    public func send(_ bytes: Data) {
        lock.withLock { task }?.send(.data(bytes)) { _ in }
    }

    public func resize(cols: Int, rows: Int) {
        guard cols > 0, rows > 0 else { return }
        lock.withLock { task }?.send(.string(TerminalFrames.resize(cols: cols, rows: rows))) { _ in }
    }

    /// Close the socket; the server then deletes the PTY.
    public func close() {
        let (t, s) = lock.withLock { (task, session) }
        t?.cancel(with: .normalClosure, reason: nil)
        s?.finishTasksAndInvalidate()
        finish()
    }

    private func receive(_ t: URLSessionWebSocketTask) {
        t.receive { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(.data(let d)):
                self.handler(.output(d))
                self.receive(t)
            case .success(.string(let s)):
                if let err = TerminalFrames.error(in: s) { self.handler(.error(err)) }
                self.receive(t)
            case .success:
                self.receive(t)
            case .failure:
                self.finish(t)
            }
        }
    }

    /// Why the upgrade was refused, from the handshake's HTTP status.
    static func refusal(status: Int) -> String? {
        switch status {
        case 401: "The terminal needs a sign-in on the public link. Sign in from Settings."
        case 403: "The server refused this host name (origin not allowed)."
        case 0, 101: nil
        default: "The server refused the terminal (HTTP \(status))."
        }
    }

    /// Report the close once. A refused upgrade is reported as an error first, whichever callback sees it.
    private func finish(_ t: URLSessionTask? = nil) {
        let first = lock.withLock { () -> Bool in
            defer { finished = true }
            return !finished
        }
        guard first else { return }
        if let http = t?.response as? HTTPURLResponse, let why = Self.refusal(status: http.statusCode) {
            handler(.error(why))
        }
        handler(.closed)
    }

    public func urlSession(_ session: URLSession, webSocketTask: URLSessionWebSocketTask, didOpenWithProtocol protocol: String?) {
        handler(.opened)
    }

    public func urlSession(_ session: URLSession, webSocketTask: URLSessionWebSocketTask,
                           didCloseWith closeCode: URLSessionWebSocketTask.CloseCode, reason: Data?) {
        finish(webSocketTask)
    }

    public func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        finish(task)
    }
}
