import Foundation

/// Number and duration formatting shared by every screen, matching the web console's wording.
public enum Format {
    /// Long duration: `3d 4h`, `2h 5m`, `4m 12s`, `9s` (fmtDur on the page).
    public static func duration(_ seconds: Double) -> String {
        let s = Int(seconds.rounded())
        let d = s / 86400, h = s % 86400 / 3600, m = s % 3600 / 60
        if d > 0 { return "\(d)d \(h)h" }
        if h > 0 { return "\(h)h \(m)m" }
        if m > 0 { return "\(m)m \(s % 60)s" }
        return "\(s)s"
    }

    /// Short duration for pills: `3d 4h`, `2h 5m`, `42m`, `9s` (fmtShort on the page).
    public static func short(_ seconds: Double) -> String {
        let s = max(0, Int(seconds.rounded()))
        let d = s / 86400, h = s % 86400 / 3600, m = s % 3600 / 60
        if d > 0 { return "\(d)d \(h)h" }
        if h > 0 { return "\(h)h \(m)m" }
        if m > 0 { return "\(m)m" }
        return "\(s)s"
    }

    /// MiB as GiB with one decimal: 17174 -> "16.8".
    public static func gib(_ mib: Double, digits: Int = 1) -> String {
        String(format: "%.\(digits)f", mib / 1024)
    }

    public static func plural(_ n: Int, _ word: String, _ plural: String? = nil) -> String {
        "\(n) \(n == 1 ? word : plural ?? word + "s")"
    }

    /// `/home/user/...` shown as `~/...`.
    public static func homePath(_ path: String) -> String {
        guard let r = path.range(of: #"^/home/[^/]+"#, options: .regularExpression) else { return path }
        return "~" + path[r.upperBound...]
    }
}
