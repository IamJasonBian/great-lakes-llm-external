import A30Kit
import Foundation
import Observation

/// App state: the chosen server, the latest GPU and model readings, the sign-in cookie and the
/// terminal session. Polls on the same cadence as the web page (GPU 2.5 s, model 5 s).
@MainActor @Observable
final class ConsoleModel {
    static let gpuPoll: Double = 2.5
    static let modelPoll: Double = 5

    var server: ConsoleServer {
        didSet { if server != oldValue { serverChanged() } }
    }
    var customServers: [ConsoleServer] {
        didSet { save(customServers, "customServers") }
    }
    private(set) var cookie: String?

    private(set) var gpu: GPUStatus?
    private(set) var gpuError: String?
    private(set) var gpuAt: Date?
    private(set) var model: ModelStatus?
    private(set) var modelError: String?
    private(set) var modelAt: Date?
    private(set) var session: SessionInfo?

    let terminal = TerminalController()
    var showSettings = false

    init() {
        server = Self.load("server") ?? ConsoleServer.presets[0]
        customServers = Self.load("customServers") ?? []
        cookie = CookieStore.load(for: server)
    }

    var client: ConsoleClient { ConsoleClient(server: server, cookie: cookie) }
    var allServers: [ConsoleServer] { ConsoleServer.presets + customServers }
    var signedInUntil: Date? { cookie.flatMap(CookieStore.expiry) }

    /// Live while the last reading is within about two poll intervals.
    func isFresh(_ at: Date?, poll: Double, now: Date = .now) -> Bool {
        guard let at else { return false }
        return now.timeIntervalSince(at) <= 2 * poll + 1
    }

    // MARK: Polling

    /// Runs until the calling task is cancelled (the view disappears or the app leaves the foreground).
    func pollGPU() async {
        while !Task.isCancelled {
            await refreshGPU()
            try? await Task.sleep(for: .seconds(Self.gpuPoll))
        }
    }

    func pollModel() async {
        while !Task.isCancelled {
            await refreshModel()
            try? await Task.sleep(for: .seconds(Self.modelPoll))
        }
    }

    func refreshGPU() async {
        let c = client
        do {
            let g = try await c.gpu()
            guard c.server == server else { return }
            gpu = g; gpuAt = .now; gpuError = nil
        } catch {
            guard c.server == server, !(error is CancellationError) else { return }
            gpuError = error.localizedDescription
        }
    }

    func refreshModel() async {
        let c = client
        do {
            let m = try await c.model()
            guard c.server == server else { return }
            model = m; modelAt = .now; modelError = nil
        } catch {
            guard c.server == server, !(error is CancellationError) else { return }
            modelError = error.localizedDescription
        }
    }

    func refreshSession() async {
        let c = client
        let s = try? await c.sessionInfo()
        guard c.server == server else { return }
        session = s
    }

    // MARK: Sign-in (public link only)

    func signIn(password: String) async throws {
        let c = try await SignIn.signIn(server: server, password: password)
        CookieStore.save(c, for: server)
        cookie = c
        await refreshSession()
    }

    func signOut() {
        CookieStore.delete(for: server)
        cookie = nil
        terminal.disconnect()
        Task { await refreshSession() }
    }

    // MARK: Servers

    func addServer(_ text: String) -> Bool {
        guard let url = ConsoleServer.parse(text) else { return false }
        let s = ConsoleServer(name: url.host ?? url.absoluteString, baseURL: url)
        if !allServers.contains(s) { customServers.append(s) }
        server = s
        return true
    }

    func removeServer(_ s: ConsoleServer) {
        customServers.removeAll { $0 == s }
        CookieStore.delete(for: s)
        if server == s { server = ConsoleServer.presets[0] }
    }

    private func serverChanged() {
        save(server, "server")
        cookie = CookieStore.load(for: server)
        gpu = nil; gpuAt = nil; gpuError = nil
        model = nil; modelAt = nil; modelError = nil
        session = nil
        terminal.disconnect()
        Task {
            await refreshSession()
            await refreshGPU()
            await refreshModel()
        }
    }

    private static func load<T: Decodable>(_ key: String) -> T? {
        UserDefaults.standard.data(forKey: key).flatMap { try? JSONDecoder().decode(T.self, from: $0) }
    }

    private func save<T: Encodable>(_ value: T, _ key: String) {
        UserDefaults.standard.set(try? JSONEncoder().encode(value), forKey: key)
    }
}
