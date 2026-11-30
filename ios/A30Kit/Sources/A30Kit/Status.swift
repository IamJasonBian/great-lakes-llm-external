import Foundation

/// How serious a state is; the views map it to a colour.
public enum Tone: Sendable, Equatable { case neutral, ok, warn, crit }

/// One glyph per state so a pill reads without colour (same set as the web page).
public enum Glyph: String, Sendable, Equatable { case live, work, idle, stopped, down, hot, throttle, off, spin }

public struct Pill: Sendable, Equatable {
    public let tone: Tone
    public let glyph: Glyph
    public let label: String

    public init(_ tone: Tone, _ glyph: Glyph, _ label: String) {
        self.tone = tone
        self.glyph = glyph
        self.label = label
    }

    public static let loading = Pill(.neutral, .spin, "Loading")
    public static let unreachable = Pill(.crit, .down, "Unreachable")
}

/// A sentence explaining a degraded state, shown above the details.
public struct Banner: Sendable, Equatable {
    public let title: String
    public let message: String
    /// Calm banners describe a deliberate state (stopped, starting) rather than a fault.
    public let calm: Bool
}

// MARK: - GPU

extension GPUStatus {
    public var maxOperating: Double { limits.maxOperating ?? 90 }
    public var isHot: Bool { temp >= maxOperating }
    public var isNearHot: Bool { temp >= maxOperating - 8 }
    public var isThrottling: Bool { !throttle.isEmpty }
    public var clockFraction: Double { clockMax > 0 ? clock / clockMax : 0 }
    public var memFraction: Double { memTotal > 0 ? memUsed / memTotal : 0 }
    public var powerFraction: Double { powerLimit > 0 ? power / powerLimit : 0 }
    public var tempScaleMax: Double { limits.shutdown ?? 100 }

    public var pill: Pill {
        if isThrottling { return Pill(.crit, .throttle, "Throttling") }
        if isHot { return Pill(.warn, .hot, "Hot") }
        if util > 0 { return Pill(.ok, .work, "Busy \(Int(util))%") }
        if !apps.isEmpty { return Pill(.ok, .live, "Loaded") }
        if let idle = idleSince { return Pill(.neutral, .idle, "Idle \(Format.short(fetchedAt - idle))") }
        return Pill(.neutral, .idle, "Idle")
    }

    public var tempTone: Tone { isHot ? .crit : isNearHot ? .warn : .neutral }

    /// "7 °C headroom." / "At max op." / "3 °C over max op."
    public var headroomText: String {
        let h = Int(maxOperating - temp)
        if h > 0 { return "\(h) °C headroom" }
        if h == 0 { return "At max op" }
        return "\(-h) °C over max op"
    }

    /// Active clock-event reasons, each with its total seconds since driver load when known.
    public var activeReasons: [(name: String, seconds: Double?)] {
        reasons.filter(\.active).map { r in
            let secs = countersS[r.name] ?? countersS[r.name.replacingOccurrences(of: "Cap", with: "Capping")]
            return (r.name, secs)
        }
    }

    public var caption: String {
        "\(Format.plural(apps.count, "process", "processes")) · \(Format.gib(memUsed)) / \(Format.gib(memTotal, digits: 0)) GiB"
    }
}

// MARK: - Model

extension ModelStatus {
    public var busySlots: Int { slots.filter(\.busy).count }
    public var slotCount: Int { totalSlots ?? slots.count }
    public var isHealthy: Bool { health == "ok" }
    private var stoppedClean: Bool { unit.active == "inactive" && unit.result == "success" }
    private var transitioning: Bool { ["activating", "reloading", "deactivating"].contains(unit.active ?? "") }

    /// Seconds since the unit last changed state, when the server reported both clocks.
    public var unitAge: Double? {
        guard let since = unit.since, let now else { return nil }
        return now - since
    }

    public var pill: Pill {
        if isHealthy { return busySlots > 0 ? Pill(.ok, .work, "Generating") : Pill(.ok, .live, "Healthy") }
        if reachable {
            if healthCode == 503 { return Pill(.warn, .spin, "Loading") }
            return Pill(.warn, .hot, health.map { "Health: \($0)" } ?? "HTTP \(healthCode ?? 0)")
        }
        switch unit.active {
        case "activating", "reloading": return Pill(.warn, .spin, "Starting")
        case "deactivating": return Pill(.neutral, .spin, "Stopping")
        default: break
        }
        if stoppedClean { return Pill(.neutral, .stopped, unitAge.map { "Stopped \(Format.short($0))" } ?? "Stopped") }
        let label = unit.active == "active" ? "Not answering" : unit.active == "failed" ? "Failed" : "Down"
        return Pill(.crit, .down, label)
    }

    /// Nil while llama-server answers; otherwise why it does not.
    public var banner: Banner? {
        if reachable { return nil }
        let state = "\(unit.active ?? "?")/\(unit.sub ?? "?")"
        let when = unit.since.map { " since \(Date(timeIntervalSince1970: $0).formatted(date: .abbreviated, time: .shortened))" } ?? ""
        let fallback = " Fields below fall back to the unit, the serve script and the log."
        if stoppedClean {
            let ago = unitAge.map { "Stopped \(Format.short($0)) ago." } ?? "Stopped."
            return Banner(title: "Model is stopped",
                          message: "\(ago) Last exit clean. Unit \(unit.name) is \(state)\(when).\(fallback)", calm: true)
        }
        if transitioning {
            return Banner(title: unit.active == "deactivating" ? "Model is stopping" : "Model is starting",
                          message: "Unit \(unit.name) is \(state)\(when). llama-server is not answering on port 8090 yet.\(fallback)",
                          calm: true)
        }
        let res = unit.result.flatMap { $0 == "success" ? nil : ", last result \($0)" } ?? ""
        return Banner(title: "Model is down",
                      message: "llama-server on port 8090 did not answer. Unit \(unit.name) is \(state)\(res)\(when).\(fallback)",
                      calm: false)
    }

    /// "Generating on 1 slot." / "Ready. No requests in progress."
    public var nowLine: String {
        busySlots > 0 ? "Generating on \(Format.plural(busySlots, "slot"))." : "Ready. No requests in progress."
    }

    public var unitLine: String {
        var s = "\(unit.name): \(unit.active ?? "?") (\(unit.sub ?? "?"))"
        if unit.active == "active", let age = unitAge {
            s += " · up \(Format.duration(age))" + (unit.pid.map { " · pid \($0)" } ?? "")
        } else if let age = unitAge {
            s += " · stopped \(Format.duration(age)) ago, result \(unit.result ?? "?")"
        } else if let r = unit.result {
            s += " · last result \(r)"
        }
        return s
    }

    public var fileLine: String {
        let path = modelPath.map(Format.homePath) ?? "--"
        let size = modelBytes.map { String(format: " · %.2f GB", Double($0) / 1e9) } ?? ""
        return path + size
    }

    public var contextLine: String {
        guard let n = nCtx else { return "--" }
        let tokens = n.formatted(.number) + " tokens"
        return totalSlots.map { tokens + " · " + Format.plural($0, "slot") } ?? tokens
    }

    /// Whether the log tail is live: the unit runs and the server answers.
    public var tailIsLive: Bool { unit.active == "active" && reachable }
}
