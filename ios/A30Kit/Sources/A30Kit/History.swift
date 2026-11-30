import Foundation

/// The four windows the web page offers, with the bucket width and refresh it uses for each.
public struct HistoryRange: Sendable, Equatable, Hashable, Identifiable, CaseIterable {
    public let key: String
    public let minutes: Int
    /// Bucket width in seconds sent as `step`.
    public let step: Int
    /// How often to refetch, in seconds.
    public let refresh: Double

    public var id: String { key }

    public static let m15 = HistoryRange(key: "15m", minutes: 15, step: 5, refresh: 5)
    public static let h1 = HistoryRange(key: "1h", minutes: 60, step: 15, refresh: 10)
    public static let h6 = HistoryRange(key: "6h", minutes: 360, step: 60, refresh: 30)
    public static let h24 = HistoryRange(key: "24h", minutes: 1440, step: 300, refresh: 60)
    public static let allCases: [HistoryRange] = [.m15, .h1, .h6, .h24]
}

/// The metrics a history chart can plot.
public enum HistoryMetric: String, Sendable, CaseIterable, Identifiable {
    case temp, clock, power, util

    public var id: String { rawValue }
    public var title: String {
        switch self {
        case .temp: "Core temp"
        case .clock: "Clock"
        case .power: "Power"
        case .util: "Util"
        }
    }
    public var unit: String {
        switch self {
        case .temp: "°C"
        case .clock: "MHz"
        case .power: "W"
        case .util: "%"
        }
    }
}

public struct HistoryPoint: Sendable, Equatable {
    public let ts: Double
    public let temp: Double?
    public let clock: Double?
    public let clockMax: Double?
    public let power: Double?
    public let util: Double?
    public let reasonsMask: Int?

    public var date: Date { Date(timeIntervalSince1970: ts) }

    public func value(_ m: HistoryMetric) -> Double? {
        switch m {
        case .temp: temp
        case .clock: clock
        case .power: power
        case .util: util
        }
    }
}

/// A plotted point carrying the index of the unbroken run it belongs to, so a chart can break
/// its line across gaps in the samples instead of drawing straight across them.
public struct PlotPoint: Sendable, Equatable, Identifiable {
    public let date: Date
    public let value: Double
    public let segment: Int
    public var id: Double { date.timeIntervalSince1970 }
}

/// GET /api/metrics/history decoded for one range.
public struct History: Sendable, Equatable {
    /// clocks_event_reasons bits that mean real throttling (not Idle or application clocks).
    public static let throttleMask = 0x4 | 0x8 | 0x20 | 0x40 | 0x80
    public static let fields = "temp,clock,clock_max,power,util,reasons_mask"

    public let range: HistoryRange
    /// Seconds between rows after bucketing.
    public let step: Double
    public let points: [HistoryPoint]

    public init(range: HistoryRange, step: Double, points: [HistoryPoint]) {
        self.range = range
        self.step = step
        self.points = points
    }

    /// Parse the server's `{interval_s, fields, rows}` reply. Rows are matched by field name, so
    /// the order the server picks does not matter; unparsable cells become nil.
    public static func decode(_ data: Data, range: HistoryRange) throws -> History {
        guard let obj = try JSONSerialization.jsonObject(with: data) as? [String: Any],
              let fields = obj["fields"] as? [String], let rows = obj["rows"] as? [[Any]]
        else { throw ConsoleError.badReply("history reply has no fields/rows") }
        let idx = Dictionary(fields.enumerated().map { ($1, $0) }, uniquingKeysWith: { a, _ in a })
        func num(_ row: [Any], _ f: String) -> Double? {
            guard let i = idx[f], i < row.count, let n = row[i] as? NSNumber else { return nil }
            let v = n.doubleValue
            return v.isFinite ? v : nil
        }
        let points = rows.compactMap { row -> HistoryPoint? in
            guard let ts = num(row, "ts") else { return nil }
            return HistoryPoint(ts: ts, temp: num(row, "temp"), clock: num(row, "clock"), clockMax: num(row, "clock_max"),
                                power: num(row, "power"), util: num(row, "util"), reasonsMask: num(row, "reasons_mask").map { Int($0) })
        }.sorted { $0.ts < $1.ts }
        let step = (obj["interval_s"] as? NSNumber)?.doubleValue ?? Double(range.step)
        return History(range: range, step: step > 0 ? step : Double(range.step), points: points)
    }

    /// Spans where the GPU was throttled; runs closer than 2.5 steps merge into one band.
    public var throttleBands: [ClosedRange<Double>] {
        var out: [ClosedRange<Double>] = []
        var open = false
        for p in points {
            let on = p.reasonsMask.map { $0 & Self.throttleMask != 0 } ?? false
            if on, open, let last = out.last, p.ts - last.upperBound <= 2.5 * step {
                out[out.count - 1] = last.lowerBound...(p.ts + step)
            } else if on {
                out.append(p.ts...(p.ts + step))
                open = true
            } else {
                open = false
            }
        }
        return out
    }

    /// The metric's points, split into segments wherever samples are more than 2.5 steps apart.
    public func plot(_ m: HistoryMetric) -> [PlotPoint] {
        var out: [PlotPoint] = []
        var seg = 0
        var prev: Double?
        for p in points {
            guard let v = p.value(m) else { continue }
            if let prev, p.ts - prev > 2.5 * step { seg += 1 }
            out.append(PlotPoint(date: p.date, value: v, segment: seg))
            prev = p.ts
        }
        return out
    }

    /// The window to draw: ending now (or at the last sample, if the clocks disagree).
    public func window(now: Double = Date().timeIntervalSince1970) -> ClosedRange<Double> {
        let end = max(now, (points.last?.ts ?? now) + step)
        return (end - Double(range.minutes * 60))...end
    }

    /// The y-axis for a metric, using the page's rules: clock 0...max clock, util 0...100,
    /// power 0...a rounded peak, temperature padded and widened to show the 90/97 °C lines when near.
    public func yDomain(_ m: HistoryMetric) -> ClosedRange<Double> {
        let vals = points.compactMap { $0.value(m) }
        guard let lo0 = vals.min(), let hi0 = vals.max() else { return 0...1 }
        switch m {
        case .clock:
            let cm = points.reversed().lazy.compactMap(\.clockMax).first
            return 0...(cm ?? Self.niceCeil(hi0, 100))
        case .util:
            return 0...100
        case .power:
            return 0...Self.niceCeil(hi0 * 1.08, 50)
        case .temp:
            var lo = (lo0 - 3).rounded(.down), hi = (hi0 + 3).rounded(.up)
            if hi >= 84 { hi = max(hi, 92) }
            if hi >= 91 { hi = max(hi, 99) }
            if hi - lo < 10 { lo = hi - 10 }
            return lo...hi
        }
    }

    /// Reference lines for a metric: 90 °C max operating and 97 °C slowdown, when in view.
    public func references(_ m: HistoryMetric) -> [Double] {
        guard m == .temp else { return [] }
        let d = yDomain(m)
        return [90, 97].filter { d.contains($0) }
    }

    /// When the first sample is well inside the window, the time history starts.
    public func startsLate(now: Double = Date().timeIntervalSince1970) -> Date? {
        guard let first = points.first?.ts else { return nil }
        return first > window(now: now).lowerBound + 2 * step ? Date(timeIntervalSince1970: first) : nil
    }

    static func niceCeil(_ v: Double, _ unit: Double) -> Double {
        max(unit, (v / unit).rounded(.up) * unit)
    }
}
