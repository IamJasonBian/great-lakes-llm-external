import A30Kit
import SwiftUI

/// Colours from the web console: teal accent, amber warn, red crit, near-black terminal.
enum Palette {
    static let accent = Color(red: 0x52 / 255, green: 0xB6 / 255, blue: 0xB8 / 255)
    static let ok = Color(red: 0x3F / 255, green: 0xB9 / 255, blue: 0x6E / 255)
    static let warn = Color(red: 0xD9 / 255, green: 0xA4 / 255, blue: 0x41 / 255)
    static let crit = Color(red: 0xE5 / 255, green: 0x48 / 255, blue: 0x4D / 255)

    static let termBackground = PlatformColor(red: 0x0D / 255, green: 0x10 / 255, blue: 0x0F / 255, alpha: 1)
    static let termForeground = PlatformColor(red: 0xE1 / 255, green: 0xE6 / 255, blue: 0xE3 / 255, alpha: 1)
    static let accentPlatform = PlatformColor(red: 0x52 / 255, green: 0xB6 / 255, blue: 0xB8 / 255, alpha: 1)

    static func color(_ tone: Tone) -> Color {
        switch tone {
        case .neutral: .secondary
        case .ok: ok
        case .warn: warn
        case .crit: crit
        }
    }
}

extension Glyph {
    /// One SF Symbol per state so a pill reads without colour.
    var symbol: String {
        switch self {
        case .live: "circle.fill"
        case .work: "waveform"
        case .idle: "circle"
        case .stopped: "pause.fill"
        case .down: "xmark"
        case .hot: "exclamationmark.triangle.fill"
        case .throttle: "chevron.down.2"
        case .off: "circle.slash"
        case .spin: "arrow.triangle.2.circlepath"
        }
    }
}

struct PillView: View {
    let pill: Pill

    var body: some View {
        let c = Palette.color(pill.tone)
        Label {
            Text(pill.label).lineLimit(1)
        } icon: {
            Image(systemName: pill.glyph.symbol)
                .symbolEffect(.pulse, isActive: pill.glyph == .spin || pill.glyph == .work)
        }
        .font(.caption.weight(.semibold))
        .foregroundStyle(pill.tone == .neutral ? Color.primary : c)
        .padding(.horizontal, 9)
        .padding(.vertical, 4)
        .background(c.opacity(0.16), in: Capsule())
        .accessibilityElement(children: .combine)
    }
}

/// "Live" or "Stale 12s", re-evaluated every second.
struct LiveMark: View {
    let at: Date?
    let poll: Double
    var label = "Live"

    var body: some View {
        TimelineView(.periodic(from: .now, by: 1)) { ctx in
            if let at {
                let age = ctx.date.timeIntervalSince(at)
                let fresh = age <= 2 * poll + 1
                Label(fresh ? label : "Stale \(Format.short(age))", systemImage: fresh ? "circle.fill" : "circle")
                    .font(.caption2)
                    .foregroundStyle(fresh ? Palette.ok : .secondary)
                    .labelStyle(.titleAndIcon)
                    .imageScale(.small)
            }
        }
    }
}

/// A horizontal meter with optional tick marks (fractions of the bar).
struct Meter: View {
    let fraction: Double
    var tone: Tone = .neutral
    var ticks: [Double] = []

    var body: some View {
        GeometryReader { geo in
            let f = min(max(fraction.isFinite ? fraction : 0, 0), 1)
            ZStack(alignment: .leading) {
                Capsule().fill(.quaternary)
                Capsule().fill(tone == .neutral ? Palette.accent : Palette.color(tone))
                    .frame(width: geo.size.width * f)
                ForEach(ticks, id: \.self) { t in
                    Rectangle().fill(.primary.opacity(0.55))
                        .frame(width: 2, height: geo.size.height + 4)
                        .offset(x: geo.size.width * min(max(t, 0), 1) - 1)
                }
            }
        }
        .frame(height: 6)
        .accessibilityHidden(true)
    }
}

/// A rounded card section.
struct Card<Content: View>: View {
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 10) { content }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(14)
            .background(.background.secondary, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
    }
}

struct BannerView: View {
    let title: String
    let message: String
    var calm = false

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title).font(.subheadline.weight(.semibold))
            Text(message).font(.footnote).foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background((calm ? Color.secondary : Palette.crit).opacity(0.14), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
    }
}

struct Chip: View {
    let text: String
    var tone: Tone = .neutral

    var body: some View {
        Text(text)
            .font(.caption.monospacedDigit())
            .padding(.horizontal, 8)
            .padding(.vertical, 4)
            .foregroundStyle(tone == .neutral ? Color.primary : Palette.color(tone))
            .background((tone == .neutral ? Color.secondary : Palette.color(tone)).opacity(0.15), in: Capsule())
    }
}

/// Wrapping row of chips.
struct FlowLayout: Layout {
    var spacing: CGFloat = 6

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let rows = arrange(width: proposal.width ?? .infinity, subviews)
        return CGSize(width: proposal.width ?? rows.width, height: rows.height)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        for (i, p) in arrange(width: bounds.width, subviews).origins.enumerated() {
            subviews[i].place(at: CGPoint(x: bounds.minX + p.x, y: bounds.minY + p.y), proposal: .unspecified)
        }
    }

    private func arrange(width: CGFloat, _ subviews: Subviews) -> (origins: [CGPoint], width: CGFloat, height: CGFloat) {
        var origins: [CGPoint] = [], x: CGFloat = 0, y: CGFloat = 0, rowH: CGFloat = 0, maxW: CGFloat = 0
        for s in subviews {
            let size = s.sizeThatFits(.unspecified)
            if x > 0, x + size.width > width { x = 0; y += rowH + spacing; rowH = 0 }
            origins.append(CGPoint(x: x, y: y))
            x += size.width + spacing
            rowH = max(rowH, size.height)
            maxW = max(maxW, x - spacing)
        }
        return (origins, maxW, y + rowH)
    }
}
