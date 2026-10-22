import Foundation
import Observation

/// Decisión del usuario sobre la referencia física. Los valores coinciden
/// con el JSON de `PUT /scans/{scan_id}/metric-reference`.
enum ReferenceDecision: String, Codable, Sendable {
    case useReference = "use_reference"
    case deferReference = "defer_reference"
}

enum ScaleSource: String, Codable, Sendable {
    case arucoScan = "aruco_scan"
    case arkitEstimated = "arkit_estimated"
    case unscaled
}

enum CalibrationStatus: String, Codable, Sendable {
    case pendingReference = "PENDING_REFERENCE"
    case referenceDetected = "REFERENCE_DETECTED"
    case validated = "VALIDATED"
    case uncalibrated = "UNCALIBRATED"
    case invalid = "INVALID"
}

enum MetricStatus: String, Codable, Sendable {
    case validated
    case approximate
    case unscaled

    /// Derivación de `docs/contracts/storage-and-result.md`. El backend es la
    /// fuente de verdad; esta función solo permite mostrar el estado en la app.
    /// `INVALID` produce `unscaled` y la app debe mostrar una advertencia.
    static func derive(scaleSource: ScaleSource, calibrationStatus: CalibrationStatus) -> MetricStatus {
        if calibrationStatus == .invalid { return .unscaled }
        switch (scaleSource, calibrationStatus) {
        case (.arucoScan, .validated): return .validated
        case (.arucoScan, .referenceDetected): return .approximate
        case (.arkitEstimated, .uncalibrated): return .approximate
        default: return .unscaled
        }
    }
}

/// Definición de la ScanIt Calibration Board (Task 006a). ArUco, no ChArUco.
/// La definición es reutilizable; la escala no: pertenece a cada escaneo y la
/// board debe aparecer en las imágenes de ese mismo recorrido (spec 03).
struct CalibrationBoardDefinition: Codable, Sendable, Equatable {
    let boardID: String
    let markerType: String
    /// Nombre del diccionario de OpenCV (`cv2.aruco`).
    let dictionary: String
    let markerIDs: [Int]

    static let scanItV1 = CalibrationBoardDefinition(
        boardID: "scanit-v1", markerType: "aruco", dictionary: "DICT_4X4_50", markerIDs: [0, 1])
}

/// Valores ajustables de la referencia (regla 7 de `docs/MVP-SCOPE.md`).
/// Los valores por defecto son supuestos iniciales.
struct ReferenceConfiguration: Sendable {
    var defaultMarkerSideM = 0.10
    var minMarkerSideM = 0.03
    var maxMarkerSideM = 0.50
    var defaultSeparationM = 1.0
    var minSeparationM = 0.30
    var maxSeparationM = 5.0
}

/// Medidas reales de lo impreso y colocado, tomadas por el usuario con regla.
/// Los nombres JSON (snake_case) se alinearán con `PUT .../metric-reference`
/// en la Task 007.
struct KnownBoardDimensions: Codable, Sendable, Equatable {
    /// Lado del marcador impreso, en metros.
    let printedMarkerSideM: Double
    /// Distancia entre los centros de los dos marcadores, en metros.
    let markerSeparationM: Double
}

enum MetricReferenceError: Error, Sendable, Equatable {
    case markerSideOutOfRange(min: Double, max: Double)
    case separationOutOfRange(min: Double, max: Double)
    case dimensionsRequired
}

/// Estado local de la preparación de la referencia. La detección ArUco y la
/// comprobación previa ocurren en el backend (006b); iOS no detecta marcadores.
@MainActor
@Observable
final class MetricReference {
    let board = CalibrationBoardDefinition.scanItV1
    let configuration: ReferenceConfiguration
    /// `nil` hasta que el usuario decide.
    private(set) var decision: ReferenceDecision?
    private(set) var dimensions: KnownBoardDimensions?

    init(configuration: ReferenceConfiguration = ReferenceConfiguration()) {
        self.configuration = configuration
    }

    /// Elige "Hacerlo después". El escaneo continúa sin escala por referencia.
    func deferReference() {
        decision = .deferReference
        dimensions = nil
    }

    /// Elige "Usar referencia" con las medidas reales registradas. Falla de
    /// forma explícita si están fuera de rango.
    func useReference(markerSideM: Double, markerSeparationM: Double) throws {
        let c = configuration
        guard (c.minMarkerSideM...c.maxMarkerSideM).contains(markerSideM) else {
            throw MetricReferenceError.markerSideOutOfRange(min: c.minMarkerSideM, max: c.maxMarkerSideM)
        }
        guard (c.minSeparationM...c.maxSeparationM).contains(markerSeparationM) else {
            throw MetricReferenceError.separationOutOfRange(min: c.minSeparationM, max: c.maxSeparationM)
        }
        dimensions = KnownBoardDimensions(printedMarkerSideM: markerSideM, markerSeparationM: markerSeparationM)
        decision = .useReference
    }

    /// Se puede pasar a la captura: pospuesta, o usada con medidas válidas.
    var isReadyToCapture: Bool {
        switch decision {
        case .deferReference: return true
        case .useReference: return dimensions != nil
        case nil: return false
        }
    }

    func reset() {
        decision = nil
        dimensions = nil
    }
}
