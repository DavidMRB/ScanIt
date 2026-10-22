import Foundation

/// Instrucciones de recorrido de la spec 02. El contenido dinámico y la
/// selección de frames pertenecen a la Task 005.
enum GuidanceInstruction: String, Sendable {
    case focusCurrentWall
    case moveSlowlySideways
    case approachCorner
    case turnToNextWall
    case coverFloor
    case coverCeiling
    case revisitUncoveredZone
}

@MainActor
protocol CaptureGuiding: AnyObject {
    var currentInstruction: GuidanceInstruction? { get }
}
