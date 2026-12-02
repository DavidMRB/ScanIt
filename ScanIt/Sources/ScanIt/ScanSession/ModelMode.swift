import Foundation

/// Modo del modelo 3D que se pide al backend: parámetro de job `model_mode`
/// (`docs/contracts/api.md`). El valor crudo es el que viaja por la red.
enum ModelMode: String, CaseIterable, Identifiable, Sendable {
    /// Habitación cerrada (suelo, techo y paredes). Rápido: el backend no ejecuta el MVS.
    case structure
    /// Malla densa con el detalle de muebles y objetos. Requiere el MVS del backend.
    case detail
    /// Las dos capas; el visor muestra primero la estructura.
    case both

    var id: String { rawValue }

    /// Lo que se ve si el usuario no elige.
    static let `default`: ModelMode = .structure

    var displayName: String {
        switch self {
        case .structure: return "Estructura"
        case .detail: return "Detalle"
        case .both: return "Ambos"
        }
    }

    /// Qué contiene el modelo y cuánto tarda el procesamiento (orientativo; depende del PC).
    var summary: String {
        switch self {
        case .structure:
            return "Habitación cerrada: suelo, techo y paredes. Es el modo más rápido."
        case .detail:
            return "Malla con el detalle de muebles y objetos, pero puede dejar huecos en paredes lisas. Tarda mucho más: el PC reconstruye en detalle."
        case .both:
            return "Estructura y detalle, y puedes cambiar entre ellas en el visor. Es el modo más lento."
        }
    }
}

enum RoomShape: String, CaseIterable, Identifiable, Sendable {
    case auto, rectangular, irregular

    var id: String { rawValue }

    var title: String {
        switch self {
        case .auto: "Automática"
        case .rectangular: "Rectangular o cuadrada"
        case .irregular: "Irregular"
        }
    }

    var summary: String {
        switch self {
        case .auto: "Orienta el cuarto con una pared y conserva los ángulos detectados."
        case .rectangular: "Ajusta las esquinas cercanas a 90° si detecta cuatro paredes compatibles."
        case .irregular: "Conserva los ángulos del recinto. Las paredes curvas se aproximan con segmentos."
        }
    }
}
