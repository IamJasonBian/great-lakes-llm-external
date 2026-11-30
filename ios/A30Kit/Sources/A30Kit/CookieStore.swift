import Foundation
import Security

/// Keeps each server's sign-in cookie in the Keychain (this device only, readable after first unlock).
/// The password itself is never stored.
public enum CookieStore {
    static let service = (Bundle.main.bundleIdentifier ?? "a30console") + ".session"

    public static func load(for server: ConsoleServer) -> String? {
        var q = query(server)
        q[kSecReturnData as String] = true
        q[kSecMatchLimit as String] = kSecMatchLimitOne
        var out: CFTypeRef?
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess, let data = out as? Data else { return nil }
        guard let value = String(data: data, encoding: .utf8), !isExpired(value) else { return nil }
        return value
    }

    public static func save(_ value: String, for server: ConsoleServer) {
        delete(for: server)
        var q = query(server)
        q[kSecValueData as String] = Data(value.utf8)
        q[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        SecItemAdd(q as CFDictionary, nil)
    }

    public static func delete(for server: ConsoleServer) {
        SecItemDelete(query(server) as CFDictionary)
    }

    /// The cookie is `<unix expiry>.<hmac>`; an expired one is useless, so treat it as absent.
    public static func isExpired(_ value: String, now: Date = Date()) -> Bool {
        guard let exp = Double(value.prefix(while: { $0 != "." })) else { return true }
        return exp <= now.timeIntervalSince1970
    }

    public static func expiry(_ value: String) -> Date? {
        Double(value.prefix(while: { $0 != "." })).map(Date.init(timeIntervalSince1970:))
    }

    static func query(_ server: ConsoleServer) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: service,
         kSecAttrAccount as String: server.id]
    }
}
