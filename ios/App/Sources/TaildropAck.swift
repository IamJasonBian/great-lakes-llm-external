// TaildropAck: tells an OTA install server this app launched. Debug builds only; App Store builds skip it.
// The server is the Info.plist key `OTABaseURL` (e.g. https://host.<tailnet>.ts.net:8443/ota); unset, it is off.
//
// Sends GET <server>/api/ack?bundle=&build=&vid= on launch and on every return to the
// foreground. A failed send is simply retried on the next foreground.
import Foundation

enum TaildropAck {
    /// The OTA server's base URL from Info.plist, if configured.
    static var base: URL? {
        (Bundle.main.object(forInfoDictionaryKey: "OTABaseURL") as? String).flatMap(URL.init(string:))
    }
}

#if DEBUG && canImport(UIKit)
import UIKit

extension TaildropAck {
    @MainActor private static var observer: NSObjectProtocol?

    /// Call once at startup, e.g. from the App's init or application(_:didFinishLaunchingWithOptions:).
    @MainActor static func start() {
        guard base != nil else { return }
        send()
        observer = NotificationCenter.default.addObserver(
            forName: UIApplication.willEnterForegroundNotification, object: nil, queue: .main
        ) { _ in MainActor.assumeIsolated { send() } }
    }

    @MainActor static func send() {
        guard let server = base?.appendingPathComponent("api/ack") else { return }
        // identifierForVendor can be nil just after a device restart; try again next foreground.
        guard let vid = UIDevice.current.identifierForVendor?.uuidString else { return }
        let info = Bundle.main.infoDictionary ?? [:]
        var c = URLComponents(url: server, resolvingAgainstBaseURL: false)!
        c.queryItems = [
            URLQueryItem(name: "bundle", value: Bundle.main.bundleIdentifier),
            URLQueryItem(name: "build", value: info["CFBundleVersion"] as? String),
            URLQueryItem(name: "vid", value: vid),
        ]
        var req = URLRequest(url: c.url!, timeoutInterval: 10)
        req.cachePolicy = .reloadIgnoringLocalCacheData
        URLSession.shared.dataTask(with: req).resume()
    }
}
#endif
