import Foundation

/// Errores explícitos al preparar un frame para el backend.
enum FrameUploadError: Error, Sendable, Equatable {
    case invalidMatrix(frameID: String, expected: Int, actual: Int)
    case nonFiniteValue(frameID: String)
    case imageUnreadable(frameID: String, reason: String)
}

/// Conversión de matrices de ARKit al contrato del paquete de captura
/// (`docs/contracts/capture-package.md`).
///
/// ARKit entrega `simd_float4x4` / `simd_float3x3` en orden column-major y
/// `CapturedFrameMetadata` los conserva así (16 y 9 floats). El backend espera
/// `values` como filas: `values[fila][columna]`. Para una matriz de orden `n`,
/// el elemento (fila r, columna c) está en `flat[c * n + r]`. No hay cambio de
/// ejes: `camera_transform` sigue siendo cámara-a-mundo de ARKit.
enum FrameMatrix {
    static func rows(columnMajor flat: [Float], order: Int, frameID: String) throws -> [[Double]] {
        guard flat.count == order * order else {
            throw FrameUploadError.invalidMatrix(frameID: frameID, expected: order * order, actual: flat.count)
        }
        guard flat.allSatisfy(\.isFinite) else { throw FrameUploadError.nonFiniteValue(frameID: frameID) }
        return (0..<order).map { r in (0..<order).map { c in Double(flat[c * order + r]) } }
    }
}

/// Matriz con la forma del contrato (`rows`, `columns`, `values`, `convention`).
struct MatrixPayload: Encodable, Sendable, Equatable {
    let rows: Int
    let columns: Int
    let values: [[Double]]
    let convention: String
}

struct FrameQualityPayload: Encodable, Sendable, Equatable {
    let blurVariance: Double
    let meanLuma: Double

    enum CodingKeys: String, CodingKey {
        case blurVariance = "blur_variance"
        case meanLuma = "mean_luma"
    }
}

/// Metadatos de un frame para `POST /scans/{id}/frames`. Las claves se fijan
/// explícitamente: no se depende de la conversión automática a snake_case.
struct FrameMetadataPayload: Encodable, Sendable, Equatable {
    let frameID: String
    let file: String
    let timestamp: Double
    let cameraTransform: MatrixPayload
    let intrinsics: MatrixPayload
    let imageWidth: Int
    let imageHeight: Int
    let trackingState: String
    let orientation: String
    let zone: String?
    let quality: FrameQualityPayload?

    enum CodingKeys: String, CodingKey {
        case frameID = "frame_id"
        case file
        case timestamp
        case cameraTransform = "camera_transform"
        case intrinsics
        case imageWidth = "image_width"
        case imageHeight = "image_height"
        case trackingState = "tracking_state"
        case orientation
        case zone
        case quality
    }

    init(frame: CandidateFrame) throws {
        let m = frame.metadata
        let id = m.frameID.uuidString
        frameID = id
        file = "frames/\(id).jpg"
        timestamp = m.timestamp
        cameraTransform = MatrixPayload(
            rows: 4, columns: 4,
            values: try FrameMatrix.rows(columnMajor: m.cameraTransform, order: 4, frameID: id),
            convention: "arkit-camera-to-world")
        intrinsics = MatrixPayload(
            rows: 3, columns: 3,
            values: try FrameMatrix.rows(columnMajor: m.intrinsics, order: 3, frameID: id),
            convention: "pixel")
        imageWidth = m.imageWidth
        imageHeight = m.imageHeight
        trackingState = m.trackingState
        orientation = m.orientation
        // El backend admite 32 caracteres como máximo.
        zone = String(frame.zone.prefix(32))
        guard frame.quality.blurVariance.isFinite, frame.quality.meanLuma.isFinite else {
            throw FrameUploadError.nonFiniteValue(frameID: id)
        }
        quality = FrameQualityPayload(blurVariance: frame.quality.blurVariance, meanLuma: frame.quality.meanLuma)
    }
}

private struct FrameBatchPayload: Encodable {
    let frames: [FrameMetadataPayload]
}

/// Un frame listo para subir: metadatos y bytes del JPEG.
struct UploadFrame: Sendable {
    let metadata: FrameMetadataPayload
    let jpeg: Data

    /// Lee la imagen del disco. Falla de forma explícita si no se puede leer.
    init(frame: CandidateFrame) throws {
        metadata = try FrameMetadataPayload(frame: frame)
        do {
            jpeg = try Data(contentsOf: frame.imageURL)
        } catch {
            throw FrameUploadError.imageUnreadable(frameID: frame.metadata.frameID.uuidString,
                                                   reason: error.localizedDescription)
        }
    }

    /// El archivo se llama `<frame_id>.jpg`, como exige el backend.
    var filename: String { "\(metadata.frameID).jpg" }
}

/// Cuerpo `multipart/form-data` de un lote: campo `metadata` (JSON
/// `{"frames": [...]}`) y un campo `files` por frame.
struct FrameBatchMultipart: Sendable {
    let boundary: String
    let body: Data

    var contentType: String { "multipart/form-data; boundary=\(boundary)" }

    init(frames: [UploadFrame], boundary: String = "scanit-\(UUID().uuidString)") throws {
        self.boundary = boundary
        let metadata = try JSONEncoder().encode(FrameBatchPayload(frames: frames.map(\.metadata)))
        var data = Data()
        func append(_ string: String) { data.append(Data(string.utf8)) }

        append("--\(boundary)\r\n")
        append("Content-Disposition: form-data; name=\"metadata\"\r\n")
        append("Content-Type: application/json\r\n\r\n")
        data.append(metadata)
        append("\r\n")
        for frame in frames {
            append("--\(boundary)\r\n")
            append("Content-Disposition: form-data; name=\"files\"; filename=\"\(frame.filename)\"\r\n")
            append("Content-Type: image/jpeg\r\n\r\n")
            data.append(frame.jpeg)
            append("\r\n")
        }
        append("--\(boundary)--\r\n")
        body = data
    }
}
