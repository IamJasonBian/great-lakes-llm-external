import Foundation

/// GET /api/gpu: one nvidia-smi reading plus the driver's limits and throttle counters.
public struct GPUStatus: Decodable, Sendable, Equatable {
    public struct Reason: Decodable, Sendable, Equatable, Hashable {
        public let name: String
        public let active: Bool
    }

    public struct Limits: Decodable, Sendable, Equatable {
        public let maxOperating: Double?
        public let slowdown: Double?
        public let shutdown: Double?
        public let memMaxOperating: Double?

        enum CodingKeys: String, CodingKey {
            case maxOperating = "max_operating", slowdown, shutdown, memMaxOperating = "mem_max_operating"
        }

        public init(maxOperating: Double? = 90, slowdown: Double? = 97, shutdown: Double? = 100, memMaxOperating: Double? = 95) {
            self.maxOperating = maxOperating
            self.slowdown = slowdown
            self.shutdown = shutdown
            self.memMaxOperating = memMaxOperating
        }
    }

    public struct Process: Decodable, Sendable, Equatable, Hashable, Identifiable {
        public let pid: Int
        public let name: String
        /// MiB of VRAM.
        public let mem: Double
        public var id: Int { pid }
        /// The executable's last path component, as the web page shows it.
        public var shortName: String { name.split(separator: "/").last.map(String.init) ?? name }
    }

    public let name: String
    public let util: Double
    /// MiB.
    public let memUsed: Double
    /// MiB.
    public let memTotal: Double
    public let temp: Double
    public let memTemp: Double?
    public let power: Double
    public let powerLimit: Double
    public let clock: Double
    public let clockMax: Double
    public let reasonsMask: Int?
    public let reasons: [Reason]
    public let throttle: [String]
    public let countersS: [String: Double]
    public let limits: Limits
    public let apps: [Process]
    public let idleSince: Double?
    public let fetchedAt: Double

    enum CodingKeys: String, CodingKey {
        case name, util, memUsed = "mem_used", memTotal = "mem_total", temp, memTemp = "mem_temp", power
        case powerLimit = "power_limit", clock, clockMax = "clock_max", reasonsMask = "reasons_mask", reasons
        case throttle, countersS = "counters_s", limits, apps, idleSince = "idle_since", fetchedAt = "fetched_at"
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = try c.decodeIfPresent(String.self, forKey: .name) ?? "GPU"
        util = try c.decodeIfPresent(Double.self, forKey: .util) ?? 0
        memUsed = try c.decodeIfPresent(Double.self, forKey: .memUsed) ?? 0
        memTotal = try c.decodeIfPresent(Double.self, forKey: .memTotal) ?? 0
        temp = try c.decodeIfPresent(Double.self, forKey: .temp) ?? 0
        memTemp = try c.decodeIfPresent(Double.self, forKey: .memTemp)
        power = try c.decodeIfPresent(Double.self, forKey: .power) ?? 0
        powerLimit = try c.decodeIfPresent(Double.self, forKey: .powerLimit) ?? 0
        clock = try c.decodeIfPresent(Double.self, forKey: .clock) ?? 0
        clockMax = try c.decodeIfPresent(Double.self, forKey: .clockMax) ?? 0
        reasonsMask = try c.decodeIfPresent(Int.self, forKey: .reasonsMask)
        reasons = try c.decodeIfPresent([Reason].self, forKey: .reasons) ?? []
        throttle = try c.decodeIfPresent([String].self, forKey: .throttle) ?? []
        countersS = try c.decodeIfPresent([String: Double].self, forKey: .countersS) ?? [:]
        limits = try c.decodeIfPresent(Limits.self, forKey: .limits) ?? Limits()
        apps = try c.decodeIfPresent([Process].self, forKey: .apps) ?? []
        idleSince = try c.decodeIfPresent(Double.self, forKey: .idleSince)
        fetchedAt = try c.decodeIfPresent(Double.self, forKey: .fetchedAt) ?? Date().timeIntervalSince1970
    }
}

/// GET /api/model: llama-server health and the systemd unit that runs it.
public struct ModelStatus: Decodable, Sendable, Equatable {
    public struct Slot: Decodable, Sendable, Equatable, Identifiable {
        public let id: Int
        public let busy: Bool
        public let nCtx: Int?
        enum CodingKeys: String, CodingKey { case id, busy, nCtx = "n_ctx" }

        public init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            id = try c.decode(Int.self, forKey: .id)
            busy = try c.decodeIfPresent(Bool.self, forKey: .busy) ?? false
            nCtx = try c.decodeIfPresent(Int.self, forKey: .nCtx)
        }
    }

    public struct Unit: Decodable, Sendable, Equatable {
        public let name: String
        public let active: String?
        public let sub: String?
        public let result: String?
        public let pid: Int?
        public let since: Double?
    }

    public let reachable: Bool
    public let healthCode: Int?
    public let health: String?
    public let alias: String?
    public let modelPath: String?
    public let modelBytes: Int64?
    public let nCtx: Int?
    public let totalSlots: Int?
    public let build: String?
    public let slots: [Slot]
    public let unit: Unit
    public let now: Double?
    public let flags: String?
    public let flagsSource: String?
    public let log: String?

    enum CodingKeys: String, CodingKey {
        case reachable, healthCode = "health_code", health, alias, modelPath = "model_path", modelBytes = "model_bytes"
        case nCtx = "n_ctx", totalSlots = "total_slots", build, slots, unit, now, flags, flagsSource = "flags_source", log
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        reachable = try c.decodeIfPresent(Bool.self, forKey: .reachable) ?? false
        healthCode = try c.decodeIfPresent(Int.self, forKey: .healthCode)
        health = try c.decodeIfPresent(String.self, forKey: .health)
        alias = try c.decodeIfPresent(String.self, forKey: .alias)
        modelPath = try c.decodeIfPresent(String.self, forKey: .modelPath)
        modelBytes = try c.decodeIfPresent(Int64.self, forKey: .modelBytes)
        nCtx = try c.decodeIfPresent(Int.self, forKey: .nCtx)
        totalSlots = try c.decodeIfPresent(Int.self, forKey: .totalSlots)
        build = try c.decodeIfPresent(String.self, forKey: .build)
        slots = try c.decodeIfPresent([Slot].self, forKey: .slots) ?? []
        unit = try c.decodeIfPresent(Unit.self, forKey: .unit)
            ?? Unit(name: "a30-model.service", active: nil, sub: nil, result: nil, pid: nil, since: nil)
        now = try c.decodeIfPresent(Double.self, forKey: .now)
        flags = try c.decodeIfPresent(String.self, forKey: .flags)
        flagsSource = try c.decodeIfPresent(String.self, forKey: .flagsSource)
        log = try c.decodeIfPresent(String.self, forKey: .log)
    }
}

/// GET /api/session: which listener answered, and whether the terminal is open to this caller.
public struct SessionInfo: Decodable, Sendable, Equatable {
    public let isPublic: Bool
    public let terminal: Bool
    public let signIn: Bool

    enum CodingKeys: String, CodingKey { case isPublic = "public", terminal, signIn = "sign_in" }

    public init(isPublic: Bool, terminal: Bool, signIn: Bool) {
        self.isPublic = isPublic
        self.terminal = terminal
        self.signIn = signIn
    }

    /// What an older server without /api/session means: the tailnet listener, terminal open.
    public static let legacy = SessionInfo(isPublic: false, terminal: true, signIn: false)
}
