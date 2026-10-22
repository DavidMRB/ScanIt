import Foundation

/// Metadatos que se conservan por frame aceptado (spec 01). Las matrices se
/// guardan en el orden column-major de `simd_float4x4` / `simd_float3x3`,
/// tal como las entrega ARKit, sin conversión de ejes. La conversión
/// ARKit → COLMAP/OpenCV se documenta en el contrato del paquete de captura.
struct CapturedFrameMetadata: Sendable {
    let frameID: UUID
    let timestamp: TimeInterval
    /// `ARCamera.transform`, 16 floats column-major, cámara-a-mundo ARKit.
    let cameraTransform: [Float]
    /// `ARCamera.intrinsics`, 9 floats column-major, en píxeles de `capturedImage`.
    let intrinsics: [Float]
    /// Dimensiones del buffer capturado; no se asumen por modelo de teléfono.
    let imageWidth: Int
    let imageHeight: Int
    /// Valores snake_case del contrato: `normal`, `not_available`,
    /// `limited_<motivo>`.
    let trackingState: String
    /// `capturedImage` siempre llega en la orientación nativa del sensor
    /// (`landscape_right`), con independencia de la orientación del dispositivo.
    let orientation: String
}

/// Frame candidato: imagen ya escrita en disco junto con los metadatos del
/// mismo `ARFrame`. Se crea solo cuando ambos existen, de modo que la
/// asociación imagen ↔ metadatos es inequívoca (`metadata.frameID` es el
/// nombre del archivo).
struct CandidateFrame: Sendable {
    let metadata: CapturedFrameMetadata
    let imageURL: URL
}

/// Contrato de captura sobre una única `ARSession`. No debe crearse una
/// `AVCaptureSession` paralela.
@MainActor
protocol FrameCapturing: AnyObject {
    func start() async throws
    func stop()
}

/// Valores ajustables de la captura (regla 7 de `docs/MVP-SCOPE.md`).
struct CaptureConfiguration: Sendable {
    /// Separación mínima entre frames candidatos, en segundos.
    var candidateInterval: TimeInterval = 0.2
    /// Calidad JPEG (0...1) de los candidatos.
    var jpegQuality: Double = 0.9
    /// Codificaciones simultáneas permitidas; si se supera, el frame se descarta
    /// y se contabiliza en `droppedFrameCount`.
    var maxInFlightWrites: Int = 2
    /// Tope de candidatos en disco; la Task 005 decide cuáles se conservan.
    var maxStoredCandidates: Int = 600
}

/// Errores explícitos de captura; no hay fallbacks silenciosos.
enum CaptureError: Error, Sendable, Equatable {
    case cameraPermissionDenied
    case worldTrackingUnsupported
    case storageUnavailable(String)
    case sessionFailed(String)
}
