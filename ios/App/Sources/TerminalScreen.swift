import A30Kit
import SwiftTerm
import SwiftUI

/// An interactive shell on the box (nvitop, htop, journalctl --user) through /api/term.
struct TerminalScreen: View {
    @Environment(ConsoleModel.self) private var model

    var body: some View {
        let term = model.terminal
        NavigationStack {
            VStack(spacing: 0) {
                status(term.state)
                TerminalHost(controller: term)
                    .background(Color(Palette.termBackground))
                    .overlay { gate(term.state) }
            }
            .background(Color(Palette.termBackground))
            .navigationTitle("Terminal")
            #if os(iOS)
            .navigationBarTitleDisplayMode(.inline)
            #endif
            .toolbar {
                ToolbarItem(placement: .primaryAction) { PillView(pill: pill(term.state)) }
            }
        }
        .task(id: model.server.id) {
            if term.state == .idle { await term.start(model: model) }
        }
    }

    @ViewBuilder private func status(_ s: TerminalController.State) -> some View {
        switch s {
        case .ended(let msg), .failed(let msg):
            HStack {
                Text(msg).font(.footnote).foregroundStyle(.secondary).lineLimit(2)
                Spacer()
                Button("Reconnect") { Task { await model.terminal.start(model: model) } }
                    .buttonStyle(.borderedProminent)
                    .controlSize(.small)
            }
            .padding(.horizontal)
            .padding(.vertical, 8)
            .background(.bar)
        case .live:
            Text("nvitop, htop, journalctl --user")
                .font(.caption2).foregroundStyle(.secondary)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal)
                .padding(.vertical, 4)
        default:
            EmptyView()
        }
    }

    @ViewBuilder private func gate(_ s: TerminalController.State) -> some View {
        if case .gated(let canSignIn) = s {
            VStack(spacing: 12) {
                Image(systemName: "lock").font(.largeTitle)
                Text(canSignIn ? "The terminal needs a sign-in on the public link."
                               : "The terminal is not offered on this public link. Pick a tailnet server in Settings.")
                    .multilineTextAlignment(.center)
                Button(canSignIn ? "Sign in" : "Open Settings") { model.showSettings = true }
                    .buttonStyle(.borderedProminent)
            }
            .padding(24)
            .foregroundStyle(Color(Palette.termForeground))
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Color(Palette.termBackground))
        }
    }

    private func pill(_ s: TerminalController.State) -> Pill {
        switch s {
        case .idle, .connecting: Pill(.neutral, .spin, "Connecting")
        case .gated(let canSignIn): Pill(.neutral, .off, canSignIn ? "Sign in" : "Tailnet only")
        case .live: Pill(.ok, .live, "Live")
        case .ended: Pill(.warn, .off, "Disconnected")
        case .failed: Pill(.crit, .down, "Error")
        }
    }
}

/// Hosts the controller's long-lived TerminalView so the session survives tab switches.
#if os(iOS)
private struct TerminalHost: UIViewRepresentable {
    let controller: TerminalController
    func makeUIView(context: Context) -> TerminalView { controller.view }
    func updateUIView(_ view: TerminalView, context: Context) {}
}
#else
private struct TerminalHost: NSViewRepresentable {
    let controller: TerminalController
    func makeNSView(context: Context) -> TerminalView { controller.view }
    func updateNSView(_ view: TerminalView, context: Context) {}
}
#endif
