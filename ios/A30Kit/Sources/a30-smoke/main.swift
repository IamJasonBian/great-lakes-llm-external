// a30-smoke: check a console server from the command line with the same client the app uses.
//   swift run a30-smoke [base-url] [--term]
// Prints GPU, model, session and history status; --term also opens a terminal session, waits for
// the shell prompt and closes it without typing anything.
import A30Kit
import Foundation

let args = CommandLine.arguments.dropFirst()
let base = args.first { !$0.hasPrefix("--") }.flatMap(ConsoleServer.parse) ?? ConsoleServer.local.baseURL
let server = ConsoleServer(name: "smoke", baseURL: base)
let client = ConsoleClient(server: server)
var failed = false

@MainActor func check(_ name: String, _ body: () async throws -> String) async {
    do { print("ok   \(name): \(try await body())") } catch {
        failed = true
        print("FAIL \(name): \(error.localizedDescription)")
    }
}

print("server \(base)")
await check("session") { let s = try await client.sessionInfo(); return "public=\(s.isPublic) terminal=\(s.terminal) signIn=\(s.signIn)" }
await check("gpu") { let g = try await client.gpu(); return "\(g.pill.label) · \(Int(g.temp)) °C · \(Int(g.clock)) MHz · \(g.caption)" }
await check("model") { let m = try await client.model(); return "\(m.pill.label) · \(m.alias ?? "-") · \(m.unitLine)" }
for r in HistoryRange.allCases {
    await check("history \(r.key)") { let h = try await client.history(r); return "\(h.points.count) rows, step \(Int(h.step)) s, \(h.throttleBands.count) throttle bands" }
}

if args.contains("--term") {
    final class Box: @unchecked Sendable { var bytes = 0; var opened = false; var error: String? }
    let box = Box()
    await withCheckedContinuation { (done: CheckedContinuation<Void, Never>) in
        let sock = TerminalSocket(request: client.terminalRequest()) { e in
            switch e {
            case .opened: box.opened = true
            case .output(let d): box.bytes += d.count
            case .error(let m): box.error = m
            case .closed: done.resume()
            }
        }
        sock.connect()
        DispatchQueue.global().asyncAfter(deadline: .now() + 4) { sock.resize(cols: 100, rows: 30) }
        DispatchQueue.global().asyncAfter(deadline: .now() + 6) { sock.close() }
    }
    let ok = box.opened && box.bytes > 0 && box.error == nil
    if !ok { failed = true }
    print("\(ok ? "ok  " : "FAIL") terminal: opened=\(box.opened) received \(box.bytes) bytes\(box.error.map { ", error: \($0)" } ?? "")")
}
exit(failed ? 1 : 0)
