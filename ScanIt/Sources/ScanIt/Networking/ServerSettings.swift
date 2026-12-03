import Foundation

/// Dirección del backend elegida por el usuario en la app. Solo se guarda la URL
/// (en `UserDefaults`); nunca credenciales. Si no hay valor guardado, manda
/// `SCANIT_API_BASE_URL` del Info.plist.
enum ServerSettings {
    static let defaultsKey = "scanit.api_base_url"

    enum ValidationError: Error, Sendable, Equatable {
        case empty
        case invalid(String)
        case unsupportedScheme(String)
        case hasCredentials
        case hasPathOrQuery
    }

    /// Dirección guardada por el usuario, si la hay.
    static func savedValue(defaults: UserDefaults = .standard) -> String? {
        guard let value = defaults.string(forKey: defaultsKey), !value.isEmpty else { return nil }
        return value
    }

    /// Valor del Info.plist (valor inicial).
    static func bundleValue(bundle: Bundle = .main) -> String? {
        guard let value = bundle.object(forInfoDictionaryKey: "SCANIT_API_BASE_URL") as? String,
              !value.isEmpty else { return nil }
        return value
    }

    /// Valor vigente: el guardado por el usuario y, si no hay, el del Info.plist.
    static func effectiveValue(defaults: UserDefaults = .standard, bundle: Bundle = .main) -> String? {
        savedValue(defaults: defaults) ?? bundleValue(bundle: bundle)
    }

    static func save(_ value: String, defaults: UserDefaults = .standard) throws -> String {
        let normalized = try normalize(value)
        defaults.set(normalized, forKey: defaultsKey)
        return normalized
    }

    /// Vuelve al valor del Info.plist.
    static func reset(defaults: UserDefaults = .standard) {
        defaults.removeObject(forKey: defaultsKey)
    }

    /// Acepta `192.168.1.15:8000` (se asume `http://`) o una URL completa. Devuelve
    /// `esquema://host[:puerto]` sin barra final. Falla de forma explícita si no es válida.
    static func normalize(_ text: String) throws -> String {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { throw ValidationError.empty }
        let candidate = trimmed.contains("://") ? trimmed : "http://\(trimmed)"
        guard let components = URLComponents(string: candidate), let host = components.host, !host.isEmpty else {
            throw ValidationError.invalid(trimmed)
        }
        guard let scheme = components.scheme?.lowercased(), ["http", "https"].contains(scheme) else {
            throw ValidationError.unsupportedScheme(components.scheme ?? "")
        }
        guard components.user == nil, components.password == nil else { throw ValidationError.hasCredentials }
        guard components.query == nil, components.fragment == nil, ["", "/"].contains(components.path) else {
            throw ValidationError.hasPathOrQuery
        }
        var origin = "\(scheme)://\(host)"
        if let port = components.port { origin += ":\(port)" }
        return origin
    }

    static func message(for error: ValidationError) -> String {
        switch error {
        case .empty: return "Escribe la dirección del backend, p. ej. 192.168.1.15:8000."
        case .invalid(let value): return "La dirección no es válida: \(value)"
        case .unsupportedScheme(let scheme): return "Solo se admite http o https (recibido: \(scheme))."
        case .hasCredentials: return "La dirección no debe llevar usuario ni contraseña."
        case .hasPathOrQuery: return "Escribe solo el servidor y el puerto, sin ruta ni parámetros."
        }
    }
}

/// Respuesta de `GET /health`.
struct HealthResponse: Decodable, Sendable, Equatable {
    let status: String
    let service: String
    let version: String
}

extension ScanItAPIClient {
    /// `GET /health` con un plazo corto: sirve para saber si el iPhone alcanza el backend.
    /// Los fallos de red llegan como `ScanItAPIError.transport`; una respuesta que no es
    /// de ScanIt, como `.server`.
    func checkHealth(timeout: TimeInterval = 5, session: URLSession = .shared) async throws -> HealthResponse {
        var request = URLRequest(url: baseURL.appendingPathComponent("health"))
        request.timeoutInterval = timeout
        request.cachePolicy = .reloadIgnoringLocalCacheData
        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await session.data(for: request)
        } catch {
            throw ScanItAPIError.transport(error.localizedDescription)
        }
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        guard (200..<300).contains(status), let health = try? decoder.decode(HealthResponse.self, from: data),
              health.service == "scanit-api" else {
            throw ScanItAPIError.server(status: status, body: try? decoder.decode(APIErrorBody.self, from: data))
        }
        return health
    }
}
