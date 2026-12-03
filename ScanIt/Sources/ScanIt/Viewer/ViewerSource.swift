import Foundation

/// Qué muestra el visor Three.js dentro del `WKWebView` (Task 014).
///
/// La app NO guarda ni pasa URLs de R2: el visor web (el mismo de la Task 013) pide
/// `GET /scans/{scan_id}/models` al backend y recibe URLs prefirmadas que caducan.
/// La app solo le indica con qué backend hablar y qué escaneo abrir, y nunca
/// tiene claves de R2.
struct ViewerConfiguration: Sendable, Equatable {
    /// Backend local (`SCANIT_API_BASE_URL` del Info.plist).
    let apiBaseURL: URL
    let scanID: String

    enum ConfigurationError: Error, Sendable, Equatable {
        case invalidScanID(String)
        case invalidAPIBaseURL(String)
    }

    /// Mismo patrón que `Identifier` del backend (`^[A-Za-z0-9_-]{1,64}$`).
    static func isValidScanID(_ value: String) -> Bool {
        (1...64).contains(value.count)
            && value.unicodeScalars.allSatisfy { scalar in
                scalar.isASCII && (CharacterSet.alphanumerics.contains(scalar) || scalar == "-" || scalar == "_")
            }
    }

    init(apiBaseURL: URL, scanID: String) throws {
        guard Self.isValidScanID(scanID) else { throw ConfigurationError.invalidScanID(scanID) }
        guard let scheme = apiBaseURL.scheme, ["http", "https"].contains(scheme), apiBaseURL.host != nil,
              apiBaseURL.user == nil, apiBaseURL.password == nil else {
            throw ConfigurationError.invalidAPIBaseURL(apiBaseURL.absoluteString)
        }
        self.apiBaseURL = apiBaseURL
        self.scanID = scanID
    }

    /// Origen (`esquema://host[:puerto]`) del backend, para la política de contenido.
    var apiOrigin: String {
        var origin = "\(apiBaseURL.scheme ?? "http")://\(apiBaseURL.host ?? "")"
        if let port = apiBaseURL.port { origin += ":\(port)" }
        return origin
    }

    private var finishPreferencesKey: String { "scanit.finish.\(apiBaseURL.absoluteString)/\(scanID)" }

    func saveFinishes(_ data: Data) {
        UserDefaults.standard.set(data, forKey: finishPreferencesKey)
    }

    /// Script que se ejecuta al inicio del documento y define `window.__SCANIT_CONFIG__`
    /// (lo lee `web/src/config.js`). Se serializa como JSON, no se interpola texto.
    func injectionScript(captureThumbnail: Bool = false) -> String {
        let preferences = UserDefaults.standard.data(forKey: finishPreferencesKey)
            .flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] } ?? [:]
        let object: [String: Any] = [
            "apiBaseUrl": apiBaseURL.absoluteString,
            "scanId": scanID,
            "embedded": true,
            "captureThumbnail": captureThumbnail,
            "finishPreferences": preferences,
        ]
        // JSONSerialization no falla con diccionarios de cadenas y booleanos.
        let data = (try? JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])) ?? Data("{}".utf8)
        let json = String(decoding: data, as: UTF8.self)
        return "window.__SCANIT_CONFIG__ = Object.freeze(\(json));"
    }
}

extension ViewerConfiguration: Identifiable {
    var id: String { scanID }
}

/// Estado de carga del visor web (los mismos valores que `data-state`).
enum ViewerLoadState: String, Sendable {
    case idle, loading, loaded, error
}

/// Mensajes que el visor web envía al código nativo (`web/src/bridge.js`).
enum ViewerBridgeMessage: Equatable, Sendable {
    case ready
    case closeViewer
    case authorizeViewer
    case state(ViewerLoadState, message: String)
    case thumbnail(Data)
    case finishes(Data)

    /// Interpreta `WKScriptMessage.body`; descarta cualquier forma inesperada.
    static func parse(_ body: Any) -> ViewerBridgeMessage? {
        guard let dictionary = body as? [String: Any], let type = dictionary["type"] as? String else { return nil }
        switch type {
        case "ready":
            return .ready
        case "closeViewer":
            return .closeViewer
        case "authorizeViewer":
            return .authorizeViewer
        case "state":
            guard let raw = dictionary["state"] as? String, let state = ViewerLoadState(rawValue: raw) else { return nil }
            return .state(state, message: (dictionary["message"] as? String) ?? "")
        case "thumbnail":
            let limit = ScanLibrary.maximumThumbnailBytes
            guard let jpeg = dictionary["jpeg"] as? String, jpeg.utf8.count <= ((limit + 2) / 3) * 4,
                  let data = Data(base64Encoded: jpeg), data.count <= limit, data.starts(with: [0xff, 0xd8, 0xff])
            else { return nil }
            return .thumbnail(data)
        case "finishes":
            guard let surfaces = dictionary["surfaces"] as? [String: [String: String]],
                  surfaces.allSatisfy({ id, values in
                      ViewerConfiguration.isValidScanID(id) && Set(values.keys) == ["color", "texture"]
                          && (values["color"] ?? "").utf8.count <= 7 && (values["texture"] ?? "").utf8.count <= 32
                  }), let data = try? JSONSerialization.data(withJSONObject: surfaces), data.count <= 32768
            else { return nil }
            return .finishes(data)
        default:
            return nil
        }
    }
}
