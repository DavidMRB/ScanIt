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

    /// Fase a la que se puede volver desde la actual; `nil` si no se puede retroceder.
    /// No hay retroceso desde la subida, el procesamiento ni el resultado: el job ya
    /// existe en el backend y se sale con sus propios botones.
    var previousPhase: ScanPhase? {
        switch phase {
        case .metricReference: return .start
        case .guidedCapture: return .metricReference
        case .review: return .guidedCapture
        default: return nil
        }
    }

    /// Retrocede una fase, si `previousPhase` lo permite. Conserva la decisión sobre la referencia.
    func goBack() {
        guard let previous = previousPhase else { return }
        phase = previous
    }

    /// Salta hacia delante a `target`; nunca retrocede (el flujo de envío puede
    /// avanzar varias fases seguidas, p. ej. una reanudación).
    func move(to target: ScanPhase) {
        let all = ScanPhase.allCases
        guard let current = all.firstIndex(of: phase), let next = all.firstIndex(of: target),
              next > current else { return }
        phase = target
    }

    /// Vuelve a la captura guiada conservando la decisión sobre la referencia.
    func restartCapture() {
        phase = .guidedCapture
        scanID = nil
    }

    func continueCapture() {
        phase = .guidedCapture
    }

    func reset() {
        phase = .start
        scanID = nil
        metricReference.reset()
    }
}
