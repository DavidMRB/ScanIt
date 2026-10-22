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

/// Estado de la preparación de la referencia en la app. La detección ArUco
/// ocurre en el backend; iOS no detecta marcadores.
@MainActor
@Observable
final class MetricReference {
    /// `nil` hasta que el usuario decide.
    var decision: ReferenceDecision?

    func reset() { decision = nil }
}
