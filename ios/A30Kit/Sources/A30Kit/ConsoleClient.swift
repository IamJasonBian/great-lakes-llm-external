import Foundation

public enum ConsoleError: Error, LocalizedError, Equatable {
    case unreachable(host: String)
    case timeout
    case http(Int, String?)
    case badReply(String)
    case signIn(String)

    public var errorDescription: String? {
        switch self {
        case .unreachable(let host): "Can't reach \(host). Check that Tailscale is on, or pick another server in Settings."
        case .timeout: "The console server did not answer in 20 s."
        case .http(let code, let msg): msg ?? "HTTP \(code) from the console server."
        case .badReply(let why): "Unexpected reply from the console server (\(why))."
        case .signIn(let msg): msg
        }
    }
}

/// Calls the console server's JSON API. Sends the sign-in cookie when there is one; sends no
/// Origin header, which the server treats as a local tool rather than a browser on another site.
public struct ConsoleClient: Sendable {
    public let server: ConsoleServer
    public let cookie: String?
    private let session: URLSession

    public init(server: ConsoleServer, cookie: String? = nil, session: URLSession = .shared) {
        self.server = server
        self.cookie = cookie
        self.session = session
    }

    public func gpu() async throws -> GPUStatus { try await get("/api/gpu") }
    public func model() async throws -> ModelStatus { try await get("/api/model") }

    /// Which listener this is and whether the terminal is open; `.legacy` for servers that predate it.
    public func sessionInfo() async throws -> SessionInfo {
        do { return try await get("/api/session") } catch ConsoleError.http(404, _) { return .legacy }
    }

    public func history(_ range: HistoryRange) async throws -> History {
        let data = try await fetch(server.url("/api/metrics/history", query: [
            URLQueryItem(name: "minutes", value: String(range.minutes)),
            URLQueryItem(name: "step", value: String(range.step)),
            URLQueryItem(name: "fields", value: History.fields),
        ]))
        return try History.decode(data, range: range)
    }

    /// The request that opens the terminal socket, carrying the sign-in cookie when there is one.
    public func terminalRequest() -> URLRequest {
        var r = URLRequest(url: server.terminalURL, timeoutInterval: 20)
        if let cookie { r.setValue("\(SignIn.cookieName)=\(cookie)", forHTTPHeaderField: "Cookie") }
        return r
    }

    func get<T: Decodable>(_ path: String) async throws -> T {
        let data = try await fetch(server.url(path))
        do { return try JSONDecoder().decode(T.self, from: data) } catch {
            throw ConsoleError.badReply(String(describing: T.self))
        }
    }

    func fetch(_ url: URL) async throws -> Data {
        var r = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 20)
        r.httpShouldHandleCookies = false
        if let cookie { r.setValue("\(SignIn.cookieName)=\(cookie)", forHTTPHeaderField: "Cookie") }
        let (data, response): (Data, URLResponse)
        do { (data, response) = try await session.data(for: r) } catch let e as URLError {
            throw e.code == .timedOut ? ConsoleError.timeout : ConsoleError.unreachable(host: url.host ?? url.absoluteString)
        }
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        let message = Self.errorMessage(in: data)
        guard code == 200, message == nil else { throw ConsoleError.http(code, message ?? Self.plainText(data)) }
        return data
    }

    /// `{"error": "..."}` bodies carry the server's own explanation.
    static func errorMessage(in data: Data) -> String? {
        (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["error"] as? String
    }

    /// Short plain-text bodies (the guard's "origin not allowed", aiohttp's 4xx text) are worth showing.
    static func plainText(_ data: Data) -> String? {
        guard data.count < 300, let s = String(data: data, encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines),
              !s.isEmpty, !s.hasPrefix("<"), !s.hasPrefix("{") else { return nil }
        return s
    }
}

/// POST /login on the public listener. The server answers a right password with a 302 and a
/// signed `a30s` cookie (30 days); a wrong one with 401, rate limiting with 429, no password set with 503.
public enum SignIn {
    public static let cookieName = "a30s"

    /// Signs in and returns the session cookie value.
    public static func signIn(server: ConsoleServer, password: String) async throws -> String {
        var r = URLRequest(url: server.url("/login"), timeoutInterval: 20)
        r.httpMethod = "POST"
        r.httpShouldHandleCookies = false
        r.setValue("application/x-www-form-urlencoded", forHTTPHeaderField: "Content-Type")
        r.httpBody = "password=\(formEncode(password))".data(using: .utf8)
        let session = URLSession(configuration: .ephemeral, delegate: NoRedirect(), delegateQueue: nil)
        defer { session.finishTasksAndInvalidate() }
        let (data, response): (Data, URLResponse)
        do { (data, response) = try await session.data(for: r) } catch let e as URLError {
            throw e.code == .timedOut ? ConsoleError.timeout : ConsoleError.unreachable(host: server.baseURL.host ?? "")
        }
        guard let http = response as? HTTPURLResponse else { throw ConsoleError.badReply("no HTTP response") }
        return try cookie(from: http, body: data, url: server.url("/login"))
    }

    /// The cookie from a sign-in reply, or the reason the server gave for refusing.
    static func cookie(from http: HTTPURLResponse, body: Data, url: URL) throws -> String {
        if (300..<400).contains(http.statusCode) {
            let headers = http.allHeaderFields.reduce(into: [String: String]()) { $0["\($1.key)"] = "\($1.value)" }
            if let c = HTTPCookie.cookies(withResponseHeaderFields: headers, for: url).first(where: { $0.name == cookieName }) {
                return c.value
            }
            // On the tailnet listener /login just redirects home: there is nothing to sign in to.
            throw ConsoleError.signIn("This server does not use sign-in. The terminal is open on the tailnet link.")
        }
        throw ConsoleError.signIn(alert(in: body) ?? "Sign-in failed (HTTP \(http.statusCode)).")
    }

    /// The `<p role="alert">` text of the server's sign-in page.
    static func alert(in body: Data) -> String? {
        guard let html = String(data: body, encoding: .utf8),
              let r = html.range(of: #"<p role="alert">([^<]+)</p>"#, options: .regularExpression)
        else { return nil }
        let inner = html[r].replacingOccurrences(of: #"<[^>]+>"#, with: "", options: .regularExpression)
        return inner.replacingOccurrences(of: "&#x27;", with: "'").replacingOccurrences(of: "&amp;", with: "&")
    }

    static func formEncode(_ s: String) -> String {
        var allowed = CharacterSet.alphanumerics
        allowed.insert(charactersIn: "-._*")
        return (s.addingPercentEncoding(withAllowedCharacters: allowed) ?? s)
    }

    /// Stops URLSession from following the 302 so the Set-Cookie header can be read.
    final class NoRedirect: NSObject, URLSessionTaskDelegate {
        func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                        newRequest request: URLRequest) async -> URLRequest? { nil }
    }
}
