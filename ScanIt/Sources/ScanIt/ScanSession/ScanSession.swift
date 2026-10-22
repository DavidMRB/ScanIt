import Foundation
import Observation

/// Fases de UX definidas en la spec 01.
enum ScanPhase: String, CaseIterable, Sendable {
    case start
    case metricReference
    case guidedCapture
    case review
    case upload
    case processing
    case result
}

/// Estado de un escaneo en la app. Solo modela el flujo de UX; la captura,
/// la subida y el seguimiento del job se conectan en tasks posteriores.
@MainActor
@Observable
final class ScanSession {
    private(set) var phase: ScanPhase = .start
    /// Identificador asignado por el backend; `nil` hasta crear el escaneo.
    var scanID: String?
    let metricReference = MetricReference()
    /// Si se solicita altura, el techo es requisito de captura (MVP-SCOPE §6).
    /// La interfaz para elegirlo llega en una task posterior.
    var requiresHeight = true

    /// Avanza a la fase siguiente. No hay avance desde `result`.
    func advance() {
        guard let index = ScanPhase.allCases.firstIndex(of: phase),
              index + 1 < ScanPhase.allCases.count else { return }
        phase = ScanPhase.allCases[index + 1]
    }

    func reset() {
        phase = .start
        scanID = nil
        metricReference.reset()
    }
}
