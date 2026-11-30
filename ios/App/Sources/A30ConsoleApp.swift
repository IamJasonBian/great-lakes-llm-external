import SwiftUI

@main
struct A30ConsoleApp: App {
    @State private var model = ConsoleModel()

    init() {
        #if DEBUG && os(iOS)
        TaildropAck.start()
        #endif
    }

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(model)
                .tint(Palette.accent)
        }
    }
}

struct RootView: View {
    @Environment(ConsoleModel.self) private var model
    @Environment(\.scenePhase) private var phase

    var body: some View {
        @Bindable var model = model
        TabView {
            GPUScreen().tabItem { Label("GPU", systemImage: "cpu") }
            ModelScreen().tabItem { Label("Model", systemImage: "brain") }
            TerminalScreen().tabItem { Label("Terminal", systemImage: "terminal") }
            SettingsScreen().tabItem { Label("Settings", systemImage: "gearshape") }
        }
        .sheet(isPresented: $model.showSettings) { SettingsScreen(isSheet: true) }
        // Poll only while the app is in the foreground; the tasks restart when it returns.
        .task(id: phase == .active) {
            guard phase == .active else { return }
            await withTaskGroup(of: Void.self) { g in
                g.addTask { await model.pollGPU() }
                g.addTask { await model.pollModel() }
            }
        }
    }
}
