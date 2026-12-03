#if os(iOS)
import CryptoKit
import Foundation
import Security

enum ScanDeletionSecurity {
    enum Failure: LocalizedError {
        case keychain(OSStatus), wrongDevice, invalidPIN, incorrectPIN, locked, pinAlreadySet

        var errorDescription: String? {
            switch self {
            case .keychain: return "No se pudo acceder al permiso de borrado de este iPhone."
            case .wrongDevice: return "Solo el iPhone que creó el escaneo puede borrar el modelo."
            case .invalidPIN: return "El PIN debe tener seis dígitos."
            case .incorrectPIN: return "El PIN es incorrecto."
            case .locked: return "Demasiados intentos. Espera cinco minutos antes de volver a probar."
            case .pinAlreadySet: return "Este escaneo ya tiene un PIN."
            }
        }
    }

    struct Proof: Encodable, Sendable {
        let requestID: String
        let issuedAt: Int
        let signature: String

        enum CodingKeys: String, CodingKey {
            case requestID = "request_id", issuedAt = "issued_at", signature
        }
    }

    private struct GuardedPIN: Codable {
        let verifier: Data
        var attempts = 0
        var retryAfter: Date?
    }

    private static let service = "scanit.r2-deletion"
    private static let deviceAccount = "device-signing-key"
    private static let maxAttempts = 5
    private static let retryDelay: TimeInterval = 5 * 60

    static func publicKeyForNewScan() throws -> String {
        if let key = try deviceKey() { return key.publicKey.rawRepresentation.base64EncodedString() }
        let key = Curve25519.Signing.PrivateKey()
        try write(key.rawRepresentation, account: deviceAccount)
        return key.publicKey.rawRepresentation.base64EncodedString()
    }

    static func signEditAuthorization(_ message: Data) throws -> String {
        guard let key = try deviceKey() else { throw Failure.wrongDevice }
        return try key.signature(for: message).base64EncodedString()
    }

    static func owns(_ scan: SavedScan) -> Bool {
        guard let expected = scan.deletionPublicKey, let key = try? deviceKey() else { return false }
        return key.publicKey.rawRepresentation.base64EncodedString() == expected
    }

    static func hasPIN(_ scan: SavedScan) throws -> Bool {
        try storedPIN(scan) != nil
    }

    static func setPIN(_ pin: String, for scan: SavedScan) throws {
        let key = try checkedKey(for: scan)
        guard pin.utf8.count == 6, pin.utf8.allSatisfy({ (48...57).contains($0) }) else { throw Failure.invalidPIN }
        guard try storedPIN(scan) == nil else { throw Failure.pinAlreadySet }
        let verifier = HMAC<SHA256>.authenticationCode(for: pinMessage(pin, scan: scan),
                                                       using: SymmetricKey(data: key.rawRepresentation))
        try storePIN(GuardedPIN(verifier: Data(verifier)), scan: scan)
    }

    static func proof(for scan: SavedScan, pin: String) throws -> Proof {
        let key = try checkedKey(for: scan)
        let now = Date()
        if var guardPIN = try storedPIN(scan) {
            if let retryAfter = guardPIN.retryAfter {
                guard now >= retryAfter else { throw Failure.locked }
                guardPIN.retryAfter = nil
                guardPIN.attempts = 0
            }
            let valid = HMAC<SHA256>.isValidAuthenticationCode(guardPIN.verifier,
                authenticating: pinMessage(pin, scan: scan), using: SymmetricKey(data: key.rawRepresentation))
            if !valid {
                guardPIN.attempts += 1
                if guardPIN.attempts >= maxAttempts { guardPIN.retryAfter = now.addingTimeInterval(retryDelay) }
                try storePIN(guardPIN, scan: scan)
                throw guardPIN.retryAfter == nil ? Failure.incorrectPIN : Failure.locked
            }
            try storePIN(GuardedPIN(verifier: guardPIN.verifier), scan: scan)
        }
        let requestID = UUID().uuidString.lowercased()
        let issuedAt = Int(now.timeIntervalSince1970)
        let message = Data("scanit-delete-r2-v1\n\(scan.scanID)\n\(requestID)\n\(issuedAt)".utf8)
        return Proof(requestID: requestID, issuedAt: issuedAt,
                     signature: try key.signature(for: message).base64EncodedString())
    }

    private static func checkedKey(for scan: SavedScan) throws -> Curve25519.Signing.PrivateKey {
        guard let expected = scan.deletionPublicKey, let key = try deviceKey(),
              key.publicKey.rawRepresentation.base64EncodedString() == expected else { throw Failure.wrongDevice }
        return key
    }

    private static func deviceKey() throws -> Curve25519.Signing.PrivateKey? {
        try read(account: deviceAccount).map { try Curve25519.Signing.PrivateKey(rawRepresentation: $0) }
    }

    private static func pinAccount(_ scan: SavedScan) -> String {
        Data(SHA256.hash(data: Data("\(scan.serverURL.absoluteString)\n\(scan.scanID)".utf8))).base64EncodedString()
    }

    private static func pinMessage(_ pin: String, scan: SavedScan) -> Data {
        Data("scanit-delete-pin-v1\n\(pinAccount(scan))\n\(pin)".utf8)
    }

    private static func storedPIN(_ scan: SavedScan) throws -> GuardedPIN? {
        try read(account: pinAccount(scan)).map { try JSONDecoder().decode(GuardedPIN.self, from: $0) }
    }

    private static func storePIN(_ pin: GuardedPIN, scan: SavedScan) throws {
        try write(JSONEncoder().encode(pin), account: pinAccount(scan))
    }

    private static func query(_ account: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
         kSecAttrAccount as String: account]
    }

    private static func read(account: String) throws -> Data? {
        var options = query(account)
        options[kSecReturnData as String] = true
        var result: CFTypeRef?
        let status = SecItemCopyMatching(options as CFDictionary, &result)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess, let data = result as? Data else { throw Failure.keychain(status) }
        return data
    }

    private static func write(_ data: Data, account: String) throws {
        let options = query(account)
        let attributes = [kSecValueData as String: data, kSecAttrAccessible as String: kSecAttrAccessibleWhenUnlockedThisDeviceOnly] as [String: Any]
        let update = SecItemUpdate(options as CFDictionary, attributes as CFDictionary)
        if update == errSecSuccess { return }
        guard update == errSecItemNotFound else { throw Failure.keychain(update) }
        let status = SecItemAdd(options.merging(attributes) { _, new in new } as CFDictionary, nil)
        guard status == errSecSuccess else { throw Failure.keychain(status) }
    }
}
#endif
