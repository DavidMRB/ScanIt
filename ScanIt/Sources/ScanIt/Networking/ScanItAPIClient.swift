import Foundation

/// Cuerpo de error del backend (`docs/contracts/api.md`).
struct APIErrorBody: Decodable, Sendable, Equatable {
    let errorCode: String
    let message: String
}

/// Errores explÃ­citos; no hay fallbacks silenciosos.
enum ScanItAPIError: Error, Sendable {
    case missingBaseURL
    case invalidBaseURL(String)
    case server(status: Int, body: APIErrorBody?)
    case transport(String)
    case notImplemented
}

/// Cliente REST del backend local. La URL base se inyecta o se lee de la clave
/// `SCANIT_API_BASE_URL` del Info.plist (nombre tomado de `docs/contracts/api.md`).
/// La clave existe en el Info.plist con valor vacío: hay que fijarla a la
/// dirección del backend en la red local (Task 006d). Los endpoints están en
/// `ScanItAPIEndpoints.swift` y `ReferenceCheckAPI.swift`.
struct ScanItAPIClient: Sendable {
    let baseURL: URL

    init(baseURLString: String) throws {
        guard let url = URL(string: baseURLString), url.scheme != nil, url.host != nil else {
            throw ScanItAPIError.invalidBaseURL(baseURLString)
        }
        baseURL = url
    }

    /// Lee la URL base del Info.plist; falla de forma explícita si no existe.
    init(bundle: Bundle = .main) throws {
        guard let value = bundle.object(forInfoDictionaryKey: "SCANIT_API_BASE_URL") as? String,
              !value.isEmpty else {
            throw ScanItAPIError.missingBaseURL
        }
        try self.init(baseURLString: value)
    }
}
