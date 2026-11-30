import A30Kit
import SwiftUI

struct GPUScreen: View {
    @Environment(ConsoleModel.self) private var model

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 14) {
                    if let err = model.gpuError {
                        BannerView(title: "GPU data unavailable", message: err)
                    }
                    if let g = model.gpu {
                        GPUReadings(g: g)
                            .opacity(model.gpuError == nil ? 1 : 0.55)
                        Card { HistorySection() }
                        if !g.activeReasons.isEmpty { Card { ReasonsSection(g: g) } }
                        Card { ProcessesSection(g: g) }
                    } else if model.gpuError == nil {
                        ProgressView("Reading nvidia-smi").padding(.top, 40)
                    }
                }
                .padding()
            }
            .refreshable { await model.refreshGPU() }
            .navigationTitle(model.gpu?.name ?? "GPU")
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    HStack(spacing: 8) {
                        LiveMark(at: model.gpuAt, poll: ConsoleModel.gpuPoll)
                        PillView(pill: model.gpu?.pill ?? (model.gpuError == nil ? .loading : .unreachable))
                    }
                }
            }
        }
    }
}

private struct GPUReadings: View {
    let g: GPUStatus

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(g.caption).font(.footnote).foregroundStyle(.secondary)
            LazyVGrid(columns: [GridItem(.flexible(), spacing: 10), GridItem(.flexible(), spacing: 10)], spacing: 10) {
                Tile(label: "Clock", value: "\(Int(g.clock))", unit: "MHz",
                     detail: "\(Int((g.clockFraction * 100).rounded()))% of \(Int(g.clockMax)) MHz max"
                        + (g.isThrottling ? " · " + g.throttle.joined(separator: " + ") : ""),
                     fraction: g.clockFraction, tone: g.isThrottling ? .crit : .neutral)
                Tile(label: "Core temp", value: "\(Int(g.temp))", unit: "°C",
                     detail: "mem \(g.memTemp.map { "\(Int($0))" } ?? "--") / \(g.limits.memMaxOperating.map { "\(Int($0))" } ?? "--") °C · \(g.headroomText)",
                     fraction: g.temp / g.tempScaleMax, tone: g.tempTone,
                     ticks: [g.limits.maxOperating, g.limits.slowdown, g.limits.shutdown].compactMap { $0 }.map { $0 / g.tempScaleMax })
                Tile(label: "Power", value: "\(Int(g.power.rounded()))", unit: "W",
                     detail: "of \(Int(g.powerLimit.rounded())) W cap", fraction: g.powerFraction)
                Tile(label: "VRAM", value: Format.gib(g.memUsed), unit: "GiB",
                     detail: "of \(Format.gib(g.memTotal, digits: 0)) GiB", fraction: g.memFraction)
                Tile(label: "Util", value: "\(Int(g.util))", unit: "%",
                     detail: Format.plural(g.apps.count, "process", "processes"), fraction: g.util / 100)
            }
            Text("Temp ticks: \(tick(g.limits.maxOperating)) max op · \(tick(g.limits.slowdown)) slowdown · \(tick(g.limits.shutdown)) shutdown °C")
                .font(.caption2).foregroundStyle(.secondary)
        }
    }

    private func tick(_ v: Double?) -> String { v.map { "\(Int($0))" } ?? "--" }
}

private struct Tile: View {
    let label: String
    let value: String
    let unit: String
    let detail: String
    let fraction: Double
    var tone: Tone = .neutral
    var ticks: [Double] = []

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(label).font(.caption).foregroundStyle(.secondary)
            HStack(alignment: .firstTextBaseline, spacing: 3) {
                Text(value).font(.title2.weight(.semibold).monospacedDigit())
                    .foregroundStyle(tone == .neutral ? Color.primary : Palette.color(tone))
                Text(unit).font(.caption).foregroundStyle(.secondary)
            }
            Meter(fraction: fraction, tone: tone, ticks: ticks)
            Text(detail).font(.caption2).foregroundStyle(.secondary).lineLimit(2, reservesSpace: true)
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(.background.secondary, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay {
            if tone != .neutral {
                RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Palette.color(tone).opacity(0.6))
            }
        }
        .accessibilityElement(children: .combine)
    }
}

private struct ReasonsSection: View {
    let g: GPUStatus

    var body: some View {
        Text("Clock event reasons").font(.subheadline.weight(.semibold))
        FlowLayout {
            ForEach(g.activeReasons, id: \.name) { r in
                Chip(text: r.name + (r.seconds.map { $0 > 0 ? " · \(Format.duration($0))" : "" } ?? ""),
                     tone: r.name == "Idle" ? .neutral : .crit)
            }
        }
    }
}

private struct ProcessesSection: View {
    let g: GPUStatus

    var body: some View {
        Text("Processes").font(.subheadline.weight(.semibold))
        if g.apps.isEmpty {
            Text("None on the GPU.").font(.footnote).foregroundStyle(.secondary)
        }
        ForEach(g.apps) { a in
            HStack {
                Text(a.shortName).font(.callout.monospaced()).lineLimit(1).truncationMode(.middle)
                Spacer()
                Text("pid \(a.pid) · \(Int(a.mem)) MiB").font(.caption.monospacedDigit()).foregroundStyle(.secondary)
            }
            .contextMenu { Text(a.name) }
        }
    }
}
