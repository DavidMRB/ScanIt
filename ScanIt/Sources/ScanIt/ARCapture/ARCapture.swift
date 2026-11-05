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

/// Frame aceptado: imagen ya escrita en disco junto con los metadatos del
/// mismo `ARFrame`. Se crea solo cuando ambos existen, de modo que la
/// asociación imagen ↔ metadatos es inequívoca (`metadata.frameID` es el
/// nombre del archivo).
struct CandidateFrame: Sendable {
    let metadata: CapturedFrameMetadata
    let imageURL: URL
    /// Indicadores de calidad calculados por ScanIt (spec 02).
    let quality: FrameQuality
    /// Zona o etapa de captura (spec 02), p. ej. `wall_3`, `floor`, `ceiling`.
    let zone: String
}

/// Contrato de captura sobre una única `ARSession`. No debe crearse una
/// `AVCaptureSession` paralela.
@MainActor
protocol FrameCapturing: AnyObject {
    func start() async throws
    func stop()
}

/// Valores ajustables de la captura (regla 7 de `docs/MVP-SCOPE.md`).
struct CaptureConfiguration: Codable, Sendable {
    /// Separación mínima entre frames evaluados, en segundos.
    var candidateInterval: TimeInterval = 0.2
    /// Calidad JPEG (0...1) de los frames aceptados.
    var jpegQuality: Double = 0.9
    /// Frames en cola de evaluación permitidos; si se supera, el frame se
    /// descarta y se contabiliza en `droppedFrameCount`.
    var maxInFlight: Int = 3
    var selection = SelectionConfiguration()
}

/// Umbrales de calidad, selección y cobertura (Task 005). Los valores son
/// puntos de partida sin calibrar con datos reales.
struct SelectionConfiguration: Codable, Sendable {
    // Calidad del frame
    /// Ancho de la imagen en escala de grises sobre la que se mide la calidad.
    var qualityImageWidth: Int = 160
    /// Varianza mínima del Laplaciano (sobre la imagen reducida).
    var minBlurVariance: Double = 30
    var minMeanLuma: Double = 40
    var maxMeanLuma: Double = 220
    var minImageWidth: Int = 1280
    var maxLinearSpeed: Double = 0.5      // m/s
    var maxAngularSpeedDegrees: Double = 45 // °/s

    // Separación respecto al último frame aceptado: basta una de las dos.
    var minTranslation: Double = 0.10     // m
    var minRotationDegrees: Double = 8

    // Cobertura
    var yawSectorCount: Int = 8
    /// Inclinación (°) a partir de la cual la vista se considera techo/suelo.
    var ceilingPitchDegrees: Double = 35
    var floorPitchDegrees: Double = -35
    /// Frames aceptados que dan por cubierta una celda.
    var framesPerCellTarget: Int = 3
    /// Tope por celda; más frames en la misma celda se rechazan por redundantes.
    var maxFramesPerCell: Int = 12
    var minAcceptedFrames: Int = 30
    var maxAcceptedFrames: Int = 400
    /// Ventana de decisiones recientes para detectar movimiento demasiado rápido.
    var recentDecisionWindow: Int = 10
    var recentSlowFraction: Double = 0.5

    // Etapa de referencia (marcadores ArUco), antes del recorrido de la habitación.
    // iOS no detecta ArUco: el contador solo garantiza vistas variadas; la
    // confirmación llega con la comprobación previa del backend (006b).
    /// Frames aceptados necesarios para poder pasar a la habitación.
    var minReferenceFrames: Int = 12
    /// Tope de frames de la etapa (sustituye al tope por celda).
    var maxReferenceFrames: Int = 40
}

/// Errores explícitos de captura; no hay fallbacks silenciosos.
enum CaptureError: Error, Sendable, Equatable {
    case cameraPermissionDenied
    case worldTrackingUnsupported
    case storageUnavailable(String)
    case sessionFailed(String)
}
