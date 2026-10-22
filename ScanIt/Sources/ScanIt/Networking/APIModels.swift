import Foundation

// Modelos de respuesta de `docs/contracts/api.md` usados por la app (Task 006d).
// Se decodifican con `keyDecodingStrategy = .convertFromSnakeCase`; las claves
// del backend (`received_frame_ids`, `value_m`, `m_real`…) no contienen
// acrónimos en mayúsculas, así que la conversión es exacta.

enum ProcessingStatus: String, Codable, Sendable {
    case queued = "QUEUED"
    case reconstructing = "RECONSTRUCTING"
    case scaling = "SCALING"
    case measuring = "MEASURING"
    case converting = "CONVERTING"
    case completed = "COMPLETED"
    case failed = "FAILED"

    var isFinal: Bool { self == .completed || self == .failed }
}

enum PublicationStatus: String, Codable, Sendable {
    case notPublished = "NOT_PUBLISHED"
    case published = "PUBLISHED"
    case failed = "FAILED"
}

struct JobSummary: Decodable, Sendable, Equatable {
    let jobId: String
    let processingStatus: ProcessingStatus
}

struct ScanResponse: Decodable, Sendable, Equatable {
    let scanId: String
    let scaleSource: ScaleSource
    let calibrationStatus: CalibrationStatus
    let metricStatus: MetricStatus
    let processingStatus: ProcessingStatus?
    let publicationStatus: PublicationStatus
    let frameCount: Int
    /// Permite reanudar una subida interrumpida sin reenviar frames.
    let receivedFrameIds: [String]
    let latestJob: JobSummary?
}

struct FrameBatchResponse: Decodable, Sendable, Equatable {
    let scanId: String
    let accepted: [String]
    let alreadyReceived: [String]
    let frameCount: Int
}

struct JobResponse: Decodable, Sendable, Equatable {
    let jobId: String
    let scanId: String
    let processingStatus: ProcessingStatus
    let stage: String?
    /// Error explícito del backend (`error_code`, `message`) si el job falló.
    let error: APIErrorBody?
    let log: String
}

/// Una medición del backend con su `m_real` y su error ya aplicados
/// (`GET /scans/{id}/measurements`).
struct Measurement: Decodable, Sendable, Equatable {
    struct Warning: Decodable, Sendable, Equatable {
        let code: String
        let message: String
    }

    let measurementId: String
    let type: String
    let label: String
    let value: Double
    /// `m` solo con escala métrica aplicada; si no, `arbitrary_unit`.
    let unit: String
    let valueM: Double?
    let metricStatus: MetricStatus
    let confidence: String
    let warnings: [Warning]
    let mReal: Double?
    let absoluteErrorM: Double?
    let relativeErrorPercent: Double?
    let errorStatus: String
}

/// Respuesta de `POST /scans/{id}/measurement-references`.
struct MeasurementReferenceResponse: Decodable, Sendable, Equatable {
    let referenceId: String
    let measurementId: String
    /// Medida real en metros.
    let mReal: Double
    let note: String?
    let createdAt: String
}

/// Entrada de `M_real` escrita por el usuario (Task 016): metros, con coma o punto decimal.
enum MRealInput {
    /// Máximo razonable para una dimensión de habitación; un valor mayor suele ser un error de unidades (cm).
    static let maxMeters = 1000.0

    /// `nil` si el texto no es un número finito mayor que 0 y no superior a `maxMeters`.
    static func parseMeters(_ text: String) -> Double? {
        let normalized = text.trimmingCharacters(in: .whitespacesAndNewlines).replacingOccurrences(of: ",", with: ".")
        guard !normalized.isEmpty, let value = Double(normalized), value.isFinite, value > 0, value <= maxMeters else {
            return nil
        }
        return value
    }
}

struct MeasurementsResponse: Decodable, Sendable, Equatable {
    let scanId: String
    let scaleSource: ScaleSource
    let calibrationStatus: CalibrationStatus
    let metricStatus: MetricStatus
    let measurements: [Measurement]
}

/// `GET /scans/{id}/models`. Cada artefacto lleva `storage_key` y, si está
/// publicado, `url` y `url_expires_at`: una URL prefirmada de Cloudflare R2
/// generada en esa petición (caduca; se vuelve a pedir). Se conserva como JSON
/// genérico hasta que el visor (Tasks 013-014) lo consuma.
struct ModelsResponse: Decodable, Sendable, Equatable {
    let scanId: String
    let publicationStatus: PublicationStatus
    let jobId: String
    let artifacts: [[String: JSONValue]]
}

/// JSON arbitrario decodificable (artefactos sin esquema definido todavía).
enum JSONValue: Decodable, Sendable, Equatable {
    case null
    case bool(Bool)
    case number(Double)
    case string(String)
    case array([JSONValue])
    case object([String: JSONValue])

    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if container.decodeNil() {
            self = .null
        } else if let value = try? container.decode(Bool.self) {
            self = .bool(value)
        } else if let value = try? container.decode(Double.self) {
            self = .number(value)
        } else if let value = try? container.decode(String.self) {
            self = .string(value)
        } else if let value = try? container.decode([JSONValue].self) {
            self = .array(value)
        } else {
            self = .object(try container.decode([String: JSONValue].self))
        }
    }
}

// MARK: - Etiquetas de interfaz

extension MetricStatus {
    /// Etiquetas de `docs/MVP-SCOPE.md` §6. "Validado" no se usa como
    /// sinónimo de preciso: `validated` significa que la referencia cumplió los
    /// criterios de consistencia, no que la precisión esté demostrada.
    var displayLabel: String {
        switch self {
        case .validated: return "Escala por referencia"
        case .approximate: return "Escala aproximada"
        case .unscaled: return "Sin escala"
        }
    }
}

extension ProcessingStatus {
    var displayLabel: String {
        switch self {
        case .queued: return "En cola"
        case .reconstructing: return "Reconstruyendo"
        case .scaling: return "Escalando y procesando geometría"
        case .measuring: return "Calculando mediciones"
        case .converting: return "Generando el modelo"
        case .completed: return "Completado"
        case .failed: return "Fallido"
        }
    }
}
