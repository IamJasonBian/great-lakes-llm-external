import A30Kit
import SwiftUI

/// Read-only view of a30-model.service (llama-server): health, file, context, slots, flags, log tail.
struct ModelScreen: View {
    @Environment(ConsoleModel.self) private var model

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 14) {
                    if let err = model.modelError {
                        BannerView(title: "Model data unavailable", message: err)
                    }
                    if let m = model.model {
                        ModelDetails(m: m, at: model.modelAt)
                            .opacity(model.modelError == nil ? 1 : 0.55)
                    } else if model.modelError == nil {
                        ProgressView("Asking llama-server").padding(.top, 40)
                    }
                }
                .padding()
            }
            .refreshable { await model.refreshModel() }
            .navigationTitle(model.model?.alias ?? "Model")
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    HStack(spacing: 8) {
                        LiveMark(at: model.modelAt, poll: ConsoleModel.modelPoll)
                        PillView(pill: model.model?.pill ?? (model.modelError == nil ? .loading : .unreachable))
                    }
                }
            }
        }
    }
}

private struct ModelDetails: View {
    let m: ModelStatus
    let at: Date?

    var body: some View {
        if let b = m.banner {
            BannerView(title: b.title, message: b.message, calm: b.calm)
        }
        if m.isHealthy {
            Card {
                Text("\(m.busySlots) of \(Format.plural(m.slotCount, "slot")) busy").font(.caption).foregroundStyle(.secondary)
                Text(m.nowLine).font(.headline)
                if m.unit.active == "active", let age = m.unitAge {
                    Text("Up \(Format.short(age))" + (m.unit.pid.map { " as pid \($0)." } ?? "."))
                        .font(.footnote).foregroundStyle(.secondary)
                }
            }
        }
        Card {
            Field("Alias", m.alias ?? "inkling-2-mini (per serve script)")
            Field("File", m.fileLine)
            Field("Context", m.contextLine)
            Field("Build", m.build ?? "--")
            Field("Unit", m.unitLine)
            Field("Endpoint", "port 8090, tailnet only")
        }
        Card {
            Text("Slots").font(.subheadline.weight(.semibold))
            if m.slots.isEmpty {
                Text(m.reachable ? "No slots reported." : "Unavailable while the server is \(m.unit.active == "inactive" && m.unit.result == "success" ? "stopped" : "down").")
                    .font(.footnote).foregroundStyle(.secondary)
            } else {
                FlowLayout {
                    ForEach(m.slots) { s in
                        Chip(text: "slot \(s.id) · \(s.busy ? "busy" : "idle")", tone: s.busy ? .ok : .neutral)
                    }
                }
            }
        }
        Card {
            Text("Serve flags" + (m.flagsSource.map { " · from \($0)" } ?? "")).font(.subheadline.weight(.semibold))
            Text(m.flags ?? "--")
                .font(.caption.monospaced())
                .textSelection(.enabled)
        }
        Card {
            HStack {
                Text("llama-server.log (tail)").font(.subheadline.weight(.semibold))
                Spacer()
                if m.tailIsLive { LiveMark(at: at, poll: ConsoleModel.modelPoll, label: "Live tail") }
            }
            ScrollView([.vertical, .horizontal]) {
                Text(m.log?.isEmpty == false ? m.log! : "(empty)")
                    .font(.system(size: 10, design: .monospaced))
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(8)
            }
            .defaultScrollAnchor(.bottomLeading)
            .frame(height: 260)
            .background(Color(Palette.termBackground), in: RoundedRectangle(cornerRadius: 8))
            .foregroundStyle(Color(Palette.termForeground))
        }
    }
}

private struct Field: View {
    let label: String
    let value: String

    init(_ label: String, _ value: String) {
        self.label = label
        self.value = value
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(label).font(.caption).foregroundStyle(.secondary)
            Text(value).font(.callout).textSelection(.enabled)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}
