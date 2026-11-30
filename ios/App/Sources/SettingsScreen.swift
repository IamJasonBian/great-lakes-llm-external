import A30Kit
import SwiftUI

struct SettingsScreen: View {
    @Environment(ConsoleModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    var isSheet = false
    @State private var newServer = ""
    @State private var badServer = false
    @State private var password = ""
    @State private var signingIn = false
    @State private var signInError: String?

    var body: some View {
        @Bindable var model = model
        NavigationStack {
            Form {
                Section {
                    Picker("Server", selection: $model.server) {
                        ForEach(model.allServers) { s in
                            VStack(alignment: .leading) {
                                Text(s.name)
                                Text(s.baseURL.absoluteString).font(.caption).foregroundStyle(.secondary)
                            }
                            .tag(s)
                        }
                    }
                    .pickerStyle(.inline)
                    .labelsHidden()
                    HStack {
                        TextField("Add server, e.g. gpu-node:9310", text: $newServer)
                            .autocorrectionDisabled()
                            #if os(iOS)
                            .textInputAutocapitalization(.never)
                            .keyboardType(.URL)
                            #endif
                            .onSubmit(add)
                        Button("Add", action: add).disabled(newServer.isEmpty)
                    }
                    if !model.customServers.isEmpty {
                        ForEach(model.customServers) { s in
                            Text(s.baseURL.absoluteString).font(.footnote)
                        }
                        .onDelete { idx in idx.map { model.customServers[$0] }.forEach(model.removeServer) }
                    }
                } header: {
                    Text("Server")
                } footer: {
                    Text(badServer ? "Enter an http:// or https:// address." :
                         "Tailnet opens everything, including the terminal, to devices on your tailnet. The public link shows GPU and model data to anyone; its terminal needs the console password.")
                }

                Section("Access") {
                    LabeledContent("Listener", value: model.session.map { $0.isPublic ? "Public link" : "Tailnet" } ?? "Unknown")
                    LabeledContent("Terminal", value: model.session.map { $0.terminal ? "Open" : $0.signIn ? "Needs sign-in" : "Not offered" } ?? "Unknown")
                    if let until = model.signedInUntil {
                        LabeledContent("Signed in until", value: until.formatted(date: .abbreviated, time: .shortened))
                        Button("Sign out", role: .destructive) { model.signOut() }
                    } else if model.session?.signIn == true {
                        SecureField("Console password", text: $password)
                            .textContentType(.password)
                            .onSubmit(signIn)
                        Button(action: signIn) {
                            HStack {
                                Text("Sign in")
                                if signingIn { Spacer(); ProgressView() }
                            }
                        }
                        .disabled(password.isEmpty || signingIn)
                        if let signInError {
                            Text(signInError).font(.footnote).foregroundStyle(Palette.crit)
                        }
                    }
                }

                Section("About") {
                    LabeledContent("Version", value: Self.version)
                    LabeledContent("Polling", value: "GPU 2.5 s · model 5 s")
                    if let ota = TaildropAck.base {
                        Link("Installs page", destination: ota.appendingPathComponent("", isDirectory: true))
                    }
                }
            }
            .navigationTitle("Settings")
            .toolbar {
                if isSheet {
                    ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } }
                }
            }
            .task(id: model.server.id) { await model.refreshSession() }
        }
    }

    private func add() {
        badServer = !model.addServer(newServer)
        if !badServer { newServer = "" }
    }

    private func signIn() {
        guard !password.isEmpty, !signingIn else { return }
        signingIn = true
        signInError = nil
        Task {
            defer { signingIn = false }
            do {
                try await model.signIn(password: password)
                password = ""
                model.terminal.disconnect()
                await model.terminal.start(model: model)
                if isSheet { dismiss() }
            } catch {
                signInError = error.localizedDescription
            }
        }
    }

    static var version: String {
        let i = Bundle.main.infoDictionary ?? [:]
        return "\(i["CFBundleShortVersionString"] as? String ?? "?") (\(i["CFBundleVersion"] as? String ?? "?"))"
    }
}
