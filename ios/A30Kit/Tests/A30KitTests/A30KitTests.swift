import Foundation
import Testing

@testable import A30Kit

private let tailnet = ConsoleServer(name: "Tailnet", baseURL: URL(string: "http://gpu-node:9310")!)
private let publicLink = ConsoleServer(name: "Public link", baseURL: URL(string: "https://gpu-node.example.ts.net")!)

// Fixtures are trimmed replies captured from the live console server on 2026-11-30.

private func fixture(_ name: String) throws -> Data {
    let url = try #require(Bundle.module.url(forResource: name, withExtension: nil, subdirectory: "Fixtures"))
    return try Data(contentsOf: url)
}

private func patched(_ name: String, _ patch: [String: Any], unit: [String: Any] = [:]) throws -> Data {
    var obj = try #require(JSONSerialization.jsonObject(with: fixture(name)) as? [String: Any])
    obj.merge(patch) { _, new in new }
    if !unit.isEmpty {
        var u = obj["unit"] as? [String: Any] ?? [:]
        u.merge(unit) { _, new in new }
        obj["unit"] = u
    }
    return try JSONSerialization.data(withJSONObject: obj)
}

private func gpu(_ patch: [String: Any] = [:]) throws -> GPUStatus {
    try JSONDecoder().decode(GPUStatus.self, from: patched("gpu.json", patch))
}

private func model(_ patch: [String: Any] = [:], unit: [String: Any] = [:]) throws -> ModelStatus {
    try JSONDecoder().decode(ModelStatus.self, from: patched("model.json", patch, unit: unit))
}

private func point(_ ts: Double, temp: Double? = nil, clock: Double? = nil, clockMax: Double? = nil,
                   power: Double? = nil, util: Double? = nil, mask: Int? = nil) -> HistoryPoint {
    HistoryPoint(ts: ts, temp: temp, clock: clock, clockMax: clockMax, power: power, util: util, reasonsMask: mask)
}

@Suite struct Decoding {
    @Test func liveGPUReply() throws {
        let g = try gpu()
        #expect(g.name == "NVIDIA A30")
        #expect(g.limits.maxOperating == 90)
        #expect(g.limits.shutdown == 100)
        #expect(!g.reasons.isEmpty)
        #expect(g.apps.first?.shortName == "llama-server")
        #expect(g.countersS["SW Thermal Slowdown"] != nil)
    }

    @Test func liveModelReply() throws {
        let m = try model()
        #expect(m.reachable)
        #expect(m.alias == "inkling-2-mini")
        #expect(m.slots.count == 1)
        #expect(m.unit.name == "a30-model.service")
        #expect(m.fileLine == "~/llm/models/Inkling-2-Mini-UD-Q4_K_M.gguf · 16.61 GB")
        #expect(m.contextLine == "32,768 tokens · 1 slot")
    }

    @Test func sessionReplies() throws {
        let pub = try JSONDecoder().decode(SessionInfo.self, from: fixture("session-public.json"))
        #expect(pub == SessionInfo(isPublic: true, terminal: false, signIn: true))
        let tail = try JSONDecoder().decode(SessionInfo.self, from: fixture("session-tailnet.json"))
        #expect(tail == SessionInfo(isPublic: false, terminal: true, signIn: false))
    }

    @Test func modelReplyWithMissingFields() throws {
        let m = try JSONDecoder().decode(ModelStatus.self, from: Data(#"{"reachable": false}"#.utf8))
        #expect(m.slots.isEmpty)
        #expect(m.unit.name == "a30-model.service")
        #expect(m.pill == Pill(.crit, .down, "Down"))
    }
}

@Suite struct GPURules {
    @Test func pillPrecedence() throws {
        #expect(try gpu(["throttle": ["SW Thermal Slowdown"], "temp": 95]).pill == Pill(.crit, .throttle, "Throttling"))
        #expect(try gpu(["throttle": [], "temp": 91]).pill == Pill(.warn, .hot, "Hot"))
        #expect(try gpu(["throttle": [], "temp": 60, "util": 37]).pill == Pill(.ok, .work, "Busy 37%"))
        #expect(try gpu(["throttle": [], "temp": 60, "util": 0]).pill == Pill(.ok, .live, "Loaded"))
        let idle = try gpu(["throttle": [], "temp": 60, "util": 0, "apps": [], "idle_since": 1000, "fetched_at": 1000 + 42 * 60])
        #expect(idle.pill == Pill(.neutral, .idle, "Idle 42m"))
    }

    @Test func temperatureTones() throws {
        #expect(try gpu(["temp": 81]).tempTone == .neutral)
        #expect(try gpu(["temp": 83]).tempTone == .warn)
        #expect(try gpu(["temp": 90]).tempTone == .crit)
        #expect(try gpu(["temp": 83]).headroomText == "7 °C headroom")
        #expect(try gpu(["temp": 93]).headroomText == "3 °C over max op")
    }

    @Test func activeReasonFindsCappingCounter() throws {
        let g = try gpu(["reasons": [["name": "SW Power Cap", "active": true], ["name": "Idle", "active": false]],
                         "counters_s": ["SW Power Capping": 12.5]])
        #expect(g.activeReasons.count == 1)
        #expect(g.activeReasons.first?.name == "SW Power Cap")
        #expect(g.activeReasons.first?.seconds == 12.5)
    }
}

@Suite struct ModelRules {
    @Test func healthyAndGenerating() throws {
        #expect(try model().pill == Pill(.ok, .live, "Healthy"))
        let busy = try model(["slots": [["id": 0, "busy": true]]])
        #expect(busy.pill == Pill(.ok, .work, "Generating"))
        #expect(busy.nowLine == "Generating on 1 slot.")
        #expect(busy.banner == nil)
    }

    @Test func loadingWhileServerAnswers503() throws {
        #expect(try model(["health": "loading model", "health_code": 503]).pill == Pill(.warn, .spin, "Loading"))
    }

    @Test func stoppedCleanIsCalm() throws {
        let m = try model(["reachable": false, "health": NSNull(), "now": 20000],
                          unit: ["active": "inactive", "sub": "dead", "result": "success", "since": 20000 - 3 * 3600])
        #expect(m.pill == Pill(.neutral, .stopped, "Stopped 3h 0m"))
        #expect(m.banner?.title == "Model is stopped")
        #expect(m.banner?.calm == true)
    }

    @Test func failedUnitIsCritical() throws {
        let m = try model(["reachable": false, "health": NSNull()], unit: ["active": "failed", "result": "exit-code"])
        #expect(m.pill == Pill(.crit, .down, "Failed"))
        #expect(m.banner?.calm == false)
        #expect(m.banner?.message.contains("last result exit-code") == true)
    }

    @Test func startingIsCalm() throws {
        let m = try model(["reachable": false, "health": NSNull()], unit: ["active": "activating", "sub": "start"])
        #expect(m.pill == Pill(.warn, .spin, "Starting"))
        #expect(m.banner?.title == "Model is starting")
    }
}

@Suite struct HistoryMaths {
    @Test func liveHistory() throws {
        let h = try History.decode(fixture("history.json"), range: .m15)
        #expect(h.step == 5)
        #expect(h.points.count == 40)
        #expect(h.points.first?.temp != nil)
        #expect(h.plot(.temp).count == 40)
    }

    @Test func fieldOrderAndNulls() throws {
        let json = #"{"interval_s": 15, "fields": ["ts","util","temp"], "rows": [[200, null, 70], [100, 5, 71], ["bad"]]}"#
        let h = try History.decode(Data(json.utf8), range: .h1)
        #expect(h.points.map(\.ts) == [100, 200])
        #expect(h.points[1].util == nil)
        #expect(h.points[0].temp == 71)
        #expect(h.plot(.util).count == 1)
    }

    @Test func gapsSplitSegments() {
        let h = History(range: .m15, step: 5, points: [0, 5, 10, 60, 65].map { point($0, temp: 70) })
        #expect(h.plot(.temp).map(\.segment) == [0, 0, 0, 1, 1])
    }

    @Test func throttleBandsMergeAndBreak() {
        // 0x20 = SW Thermal Slowdown (a throttle); 0x1 = Idle (not one).
        let masks: [(Double, Int)] = [(0, 0x20), (5, 0x20), (10, 0x1), (15, 0x20), (100, 0x20)]
        let h = History(range: .m15, step: 5, points: masks.map { point($0.0, mask: $0.1) })
        #expect(h.throttleBands == [0...10, 15...20, 100...105])
    }

    @Test func yDomains() {
        let h = History(range: .m15, step: 5, points: [
            point(0, temp: 80, clock: 900, clockMax: 1440, power: 50, util: 10, mask: 0),
            point(5, temp: 86, clock: 1440, clockMax: 1440, power: 120, util: 10, mask: 0),
        ])
        #expect(h.yDomain(.temp) == 77...99)
        #expect(h.references(.temp) == [90, 97])
        #expect(h.yDomain(.clock) == 0...1440)
        #expect(h.yDomain(.power) == 0...150)
        #expect(h.yDomain(.util) == 0...100)
    }
}

@Suite struct ServerAndSignIn {
    @Test func urls() {
        #expect(tailnet.url("/api/gpu").absoluteString == "http://gpu-node:9310/api/gpu")
        #expect(tailnet.terminalURL.absoluteString == "ws://gpu-node:9310/api/term")
        #expect(publicLink.terminalURL.absoluteString == "wss://gpu-node.example.ts.net/api/term")
        #expect(ConsoleServer.parse("gpu-node:9310")?.absoluteString == "http://gpu-node:9310")
        #expect(ConsoleServer.parse("ftp://x") == nil)
        #expect(ConsoleServer.parse("  ") == nil)
    }

    @Test func cookieFromRedirect() throws {
        let url = publicLink.url("/login")
        let http = try #require(HTTPURLResponse(url: url, statusCode: 302, httpVersion: nil, headerFields: [
            "Location": "/", "Set-Cookie": "a30s=1798611090.abc123; HttpOnly; Max-Age=2592000; Path=/; SameSite=Strict; Secure",
        ]))
        #expect(try SignIn.cookie(from: http, body: Data(), url: url) == "1798611090.abc123")
    }

    @Test func wrongPasswordMessageComesFromThePage() throws {
        let url = publicLink.url("/login")
        let http = try #require(HTTPURLResponse(url: url, statusCode: 401, httpVersion: nil, headerFields: nil))
        let page = Data(#"<form><button>Sign in</button><p role="alert">Wrong password.</p></form>"#.utf8)
        #expect(throws: ConsoleError.signIn("Wrong password.")) { try SignIn.cookie(from: http, body: page, url: url) }
    }

    @Test func tailnetLoginRedirectHasNoCookie() throws {
        let url = tailnet.url("/login")
        let http = try #require(HTTPURLResponse(url: url, statusCode: 302, httpVersion: nil, headerFields: ["Location": "/"]))
        #expect(throws: ConsoleError.self) { try SignIn.cookie(from: http, body: Data(), url: url) }
    }

    @Test func cookieExpiry() {
        #expect(CookieStore.isExpired("100.abc", now: Date(timeIntervalSince1970: 200)))
        #expect(!CookieStore.isExpired("300.abc", now: Date(timeIntervalSince1970: 200)))
        #expect(CookieStore.isExpired("garbage"))
    }

    @Test func formEncoding() {
        #expect(SignIn.formEncode("a b&c=d+é") == "a%20b%26c%3Dd%2B%C3%A9")
    }

    @Test func terminalFrames() {
        #expect(TerminalFrames.resize(cols: 80, rows: 24) == #"{"type":"resize","cols":80,"rows":24}"#)
        #expect(TerminalFrames.error(in: #"{"type":"error","error":"Terminal closed: 4001"}"#) == "Terminal closed: 4001")
        #expect(TerminalFrames.error(in: "plain output") == nil)
    }

    @Test func format() {
        #expect(Format.duration(3 * 86400 + 4 * 3600 + 59) == "3d 4h")
        #expect(Format.duration(125) == "2m 5s")
        #expect(Format.short(125) == "2m")
        #expect(Format.gib(17174) == "16.8")
    }
}
