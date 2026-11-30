import A30Kit
import Charts
import SwiftUI

/// Temp, clock, power and util over 15m / 1h / 6h / 24h from /api/metrics/history, with throttled
/// spans shaded and the 90/97 °C limits drawn on the temperature chart. Touch a chart to read a value.
struct HistorySection: View {
    @Environment(ConsoleModel.self) private var model
    @AppStorage("historyRange") private var rangeKey = HistoryRange.h1.key
    @State private var history: History?
    @State private var error: String?
    @State private var selected: Date?

    private var range: HistoryRange { HistoryRange.allCases.first { $0.key == rangeKey } ?? .h1 }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("History").font(.subheadline.weight(.semibold))
                Spacer()
                Picker("Range", selection: $rangeKey) {
                    ForEach(HistoryRange.allCases) { Text($0.key).tag($0.key) }
                }
                .pickerStyle(.segmented)
                .frame(maxWidth: 220)
            }
            if let error {
                Text("Couldn’t load history (\(error))\(history == nil ? "" : "; showing last data"). Retrying…")
                    .font(.caption).foregroundStyle(Palette.crit)
            } else if let start = history?.startsLate() {
                Text("History starts \(start.formatted(date: .omitted, time: .shortened))")
                    .font(.caption).foregroundStyle(.secondary)
            }
            if let history {
                if history.points.isEmpty {
                    Text("No samples yet").font(.footnote).foregroundStyle(.secondary)
                } else {
                    ForEach(HistoryMetric.allCases) { m in
                        MetricChart(history: history, metric: m, selected: $selected)
                    }
                }
            } else if error == nil {
                ProgressView().frame(maxWidth: .infinity, minHeight: 80)
            }
        }
        .task(id: "\(rangeKey)|\(model.server.id)") {
            history = nil
            error = nil
            while !Task.isCancelled {
                do {
                    history = try await model.client.history(range)
                    error = nil
                } catch is CancellationError {
                    return
                } catch {
                    self.error = error.localizedDescription
                }
                try? await Task.sleep(for: .seconds(range.refresh))
            }
        }
    }
}

private struct Band: Identifiable {
    let range: ClosedRange<Double>
    var id: Double { range.lowerBound }
}

private struct MetricChart: View {
    let history: History
    let metric: HistoryMetric
    @Binding var selected: Date?

    var body: some View {
        let points = history.plot(metric)
        let window = history.window()
        let domain = history.yDomain(metric)
        let readout = selected.flatMap { nearest($0, in: points) } ?? points.last

        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline) {
                Text(metric.title).font(.caption.weight(.semibold))
                Spacer()
                if let r = readout {
                    Text("\(r.date.formatted(date: .omitted, time: history.step < 60 ? .standard : .shortened))  \(Int(r.value.rounded())) \(metric.unit)")
                        .font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                }
            }
            Chart {
                ForEach(history.throttleBands.map(Band.init)) { b in
                    RectangleMark(xStart: .value("From", Date(timeIntervalSince1970: b.range.lowerBound)),
                                  xEnd: .value("To", Date(timeIntervalSince1970: b.range.upperBound)))
                        .foregroundStyle(Palette.crit.opacity(0.16))
                }
                ForEach(history.references(metric), id: \.self) { ref in
                    RuleMark(y: .value("Limit", ref))
                        .foregroundStyle(ref >= 97 ? Palette.crit : Palette.warn)
                        .lineStyle(StrokeStyle(lineWidth: 1, dash: [4, 3]))
                }
                ForEach(points) { p in
                    LineMark(x: .value("Time", p.date), y: .value(metric.title, p.value), series: .value("Run", p.segment))
                        .foregroundStyle(Palette.accent)
                        .lineStyle(StrokeStyle(lineWidth: 1.6))
                }
                if let s = selected, let r = nearest(s, in: points) {
                    RuleMark(x: .value("Selected", r.date)).foregroundStyle(.secondary.opacity(0.5))
                    PointMark(x: .value("Time", r.date), y: .value(metric.title, r.value))
                        .foregroundStyle(Palette.accent).symbolSize(24)
                }
            }
            .chartXScale(domain: Date(timeIntervalSince1970: window.lowerBound)...Date(timeIntervalSince1970: window.upperBound))
            .chartYScale(domain: domain)
            .chartYAxis {
                AxisMarks(position: .leading, values: .automatic(desiredCount: 3)) { _ in
                    AxisGridLine()
                    AxisValueLabel()
                }
            }
            .chartXAxis {
                AxisMarks(values: .automatic(desiredCount: 4)) { _ in
                    AxisGridLine()
                    AxisValueLabel(format: .dateTime.hour().minute())
                }
            }
            .chartXSelection(value: $selected)
            .frame(height: 96)
            .accessibilityLabel("\(metric.title) history")
        }
    }

    private func nearest(_ date: Date, in points: [PlotPoint]) -> PlotPoint? {
        guard let p = points.min(by: { abs($0.date.timeIntervalSince(date)) < abs($1.date.timeIntervalSince(date)) }),
              abs(p.date.timeIntervalSince(date)) <= 2.5 * history.step else { return nil }
        return p
    }
}
