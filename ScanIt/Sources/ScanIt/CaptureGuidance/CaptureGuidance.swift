import Foundation
import Observation

/// Instrucciones de recorrido de la spec 02. `approachCorner` no se emite
/// todavía: las esquinas no se pueden inferir solo con poses.
enum GuidanceInstruction: String, Sendable {
    case focusCurrentWall
    case moveSlowlySideways
    case approachCorner
    case turnToNextWall
    case coverFloor
    case coverCeiling
    case revisitUncoveredZone
    /// Etapa de referencia: enfocar los marcadores ArUco desde varios ángulos.
    case captureReferenceMarkers
    /// Etapa de referencia con frames suficientes: pasar al recorrido de la habitación.
    case continueToRoom
}

@MainActor
protocol CaptureGuiding: AnyObject {
    var currentInstruction: GuidanceInstruction? { get }
    /// `true` cuando la cobertura heurística permite cerrar el escaneo.
    var canFinish: Bool { get }
    /// Qué falta; vacío si `canFinish`. Permite avisar antes de terminar.
    var insufficiencies: [InsufficiencyReason] { get }
}

/// Estado de guía observable por la interfaz; lo alimenta `ARFrameCapture`.
@MainActor
@Observable
final class CaptureGuidanceState: CaptureGuiding {
    private(set) var snapshot = GuidanceSnapshot()

    var currentInstruction: GuidanceInstruction? { snapshot.instruction }
    var canFinish: Bool { snapshot.canFinish }
    var insufficiencies: [InsufficiencyReason] { snapshot.insufficiencies }

    func update(_ snapshot: GuidanceSnapshot) { self.snapshot = snapshot }
    func reset() { snapshot = GuidanceSnapshot() }
}
