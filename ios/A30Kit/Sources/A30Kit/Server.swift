import Foundation

/// A console server the app can talk to.
///
/// The box runs one `server.py` with two listeners:
/// - tailnet, e.g. `http://gpu-node:9310`: everything open, including the terminal, to tailnet devices;
/// - public, e.g. `https://gpu-node.<tailnet>.ts.net` (Tailscale Funnel to loopback :9319): GPU and model
///   data open, terminal behind a password sign-in.
///
/// No addresses are built in: the app's Info.plist lists presets under `A30ConsoleServers`
/// (an array of `{name, url}`), and people add more in Settings.
public struct ConsoleServer: Codable, Sendable, Equatable, Hashable, Identifiable {
    public var name: String
    public var baseURL: URL

    public var id: String { baseURL.absoluteString }

    public init(name: String, baseURL: URL) {
        self.name = name
        self.baseURL = baseURL
    }

    /// The console on this machine (`run.sh` in laptop mode); the fallback when no presets are configured.
    public static let local = ConsoleServer(name: "This Mac", baseURL: URL(string: "http://localhost:9310")!)

    /// Presets from an Info.plist-style dictionary: `A30ConsoleServers = [{name, url}, …]`.
    public static func presets(from info: [String: Any]?) -> [ConsoleServer] {
        let rows = info?["A30ConsoleServers"] as? [[String: Any]] ?? []
        let found = rows.compactMap { row -> ConsoleServer? in
            guard let text = row["url"] as? String, let url = parse(text) else { return nil }
            return ConsoleServer(name: row["name"] as? String ?? url.host ?? text, baseURL: url)
        }
        return found.isEmpty ? [.local] : found
    }

    /// Presets from the main bundle's Info.plist.
    public static var presets: [ConsoleServer] { presets(from: Bundle.main.infoDictionary) }

    /// The URL for a path on this server, e.g. `/api/gpu`.
    public func url(_ path: String, query: [URLQueryItem] = []) -> URL {
        var c = URLComponents(url: baseURL, resolvingAgainstBaseURL: false)!
        let base = c.path.hasSuffix("/") ? String(c.path.dropLast()) : c.path
        c.path = base + path
        c.queryItems = query.isEmpty ? nil : query
        return c.url!
    }

    /// `ws://` or `wss://` for the terminal socket, matching the base URL's scheme.
    public var terminalURL: URL {
        var c = URLComponents(url: url("/api/term"), resolvingAgainstBaseURL: false)!
        c.scheme = baseURL.scheme == "https" ? "wss" : "ws"
        return c.url!
    }

    /// Parse what a person typed in Settings: adds `http://` when no scheme is given.
    public static func parse(_ text: String) -> URL? {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty else { return nil }
        let withScheme = t.contains("://") ? t : "http://" + t
        guard let u = URL(string: withScheme), let scheme = u.scheme?.lowercased(),
              scheme == "http" || scheme == "https", u.host?.isEmpty == false else { return nil }
        return u
    }
}
