import Foundation

/// Motivo de rechazo de un frame; se registra en el log de selección.
enum RejectionReason: String, Codable, Sendable {
    case trackingNotNormal = "tracking_not_normal"
    case lowResolution = "low_resolution"
    case excessiveLinearSpeed = "excessive_linear_speed"
    case excessiveAngularSpeed = "excessive_angular_speed"
    case blurry
    case underexposed
    case overexposed
    case insufficientSeparation = "insufficient_separation"
    case redundantZone = "redundant_zone"
    case referenceLimitReached = "reference_limit_reached"
    case acceptedLimitReached = "accepted_limit_reached"

    var isTooFast: Bool {
        self == .excessiveLinearSpeed || self == .excessiveAngularSpeed || self == .blurry
    }
}

enum SelectionDecision: Sendable {
    case accepted(zone: String)
    case rejected(RejectionReason, zone: String)
}

/// Etapa del recorrido. Con "Usar referencia", la captura empieza por los
/// marcadores ArUco y sigue con la habitación en la misma `ARSession` (la
/// referencia debe estar en el mismo escaneo, MVP-SCOPE §6). Sin referencia
/// solo existe `room`.
enum CaptureStage: String, Codable, Sendable {
    case reference
    case room
}

/// Zonas de captura (spec 02) que se envían al backend en `zone`.
enum CaptureZone {
    /// Frames de la etapa de referencia (marcadores ArUco).
    static let reference = "reference"
    static let floor = "floor"
    static let ceiling = "ceiling"
    static let wallPrefix = "wall_"

    /// Texto para la interfaz. `wall_N` es un **sector de orientación** (hacia dónde
    /// apunta el iPhone, en porciones iguales de 360°), no una pared detectada.
    static func displayName(_ zone: String) -> String {
        switch zone {
        case reference: return "marcadores"
        case floor: return "suelo"
        case ceiling: return "techo"
        case "": return "—"
        default:
            if zone.hasPrefix(wallPrefix), let index = Int(zone.dropFirst(wallPrefix.count)) {
                return "sector \(index + 1)"
            }
            return zone
        }
    }
}

/// Motivos por los que aún no se puede finalizar el escaneo.
enum InsufficiencyReason: Hashable, Codable, Sendable {
    /// La captura sigue en la etapa de marcadores; falta el recorrido de la habitación.
    case referenceStageActive
    case tooFewFrames
    case wallSectorUncovered(Int)
    case floorUncovered
    case ceilingUncovered
}

/// Estado de cobertura y guía para la interfaz.
struct GuidanceSnapshot: Sendable {
    var instruction: GuidanceInstruction?
    var canFinish = false
    var insufficiencies: [InsufficiencyReason] = []
    var acceptedCount = 0
    var rejectedCount = 0
    var wallSectorCounts: [Int] = []
    var floorCount = 0
    var ceilingCount = 0
    var currentZone = ""
    /// Rumbo actual del iPhone en grados (`atan2(forward.x, -forward.z)`, mundo ARKit),
    /// 0 = -Z, positivo hacia +X. `nil` hasta evaluar el primer frame.
    var currentYawDegrees: Double?
    /// Frames aceptados que dan por cubierta una celda (`framesPerCellTarget`).
    var cellTarget = 0
    /// El techo cuenta para la cobertura (se pidió altura).
    var requiresCeiling = false
    var stage: CaptureStage = .room
    /// Frames aceptados en la etapa de referencia.
    var referenceCount = 0
    var minReferenceFrames = 0
    var maxReferenceFrames = 0
    /// En la etapa de referencia: ya hay frames suficientes para pasar a la habitación.
    var canContinueToRoom = false
}

struct SelectionLogEntry: Codable, Sendable {
    let timestamp: TimeInterval
    let accepted: Bool
    let rejectionReason: RejectionReason?
    let zone: String
    let blurVariance: Double
    let meanLuma: Double
    let linearSpeed: Double
    let angularSpeedDegrees: Double
}

/// Registro de la heurística (criterio de la Task 005): configuración usada y
/// una entrada por frame evaluado, para poder ajustar los umbrales después.
struct SelectionLog: Codable, Sendable {
    let heuristicVersion: Int
    let requiresHeight: Bool
    let configuration: SelectionConfiguration
    let entries: [SelectionLogEntry]
}

/// Selección automática por calidad, separación y cobertura. Solo usa poses
/// ARKit y calidad de imagen; la validación de solapamiento visual la hace
/// COLMAP después. Debe llamarse en orden de timestamp desde una cola serie.
///
/// Geometría (mundo ARKit, y arriba, cámara mira hacia -Z local):
/// `forward = -columna2`, `pitch = asin(forward.y)`,
/// `yaw = atan2(forward.x, -forward.z)`. Las vistas con pitch dentro de
/// [floor, ceiling] son pared y se asignan a uno de `yawSectorCount` sectores.
///
/// Etapa de referencia: todos los frames van a la zona `reference`, con su
/// propio tope (`maxReferenceFrames`) en lugar del tope por celda, para que
/// los marcadores no se descarten como "zona redundante". Esos frames no
/// cuentan para la cobertura de sectores, suelo y techo.
final class FrameSelector: @unchecked Sendable {
    /// 2: etapa de referencia (zona `reference`).
    static let heuristicVersion = 2

    private let config: SelectionConfiguration
    private let requiresHeight: Bool
    private let lock = NSLock()

    private var stage: CaptureStage
    private var previousPose: (timestamp: TimeInterval, transform: [Float])?
    private var lastAccepted: [Float]?
    private var wallCounts: [Int]
    private var floorCount = 0
    private var ceilingCount = 0
    private var referenceCount = 0
    private var accepted = 0
    private var passStartCount = 0
    private var passCellCounts: [Cell: Int] = [:]
    private var rejected = 0
    private var recent: [Bool] = []   // true = rechazo por velocidad/desenfoque
    private var entries: [SelectionLogEntry] = []
    private var currentZone = ""
    private var currentYawDegrees: Double?
    private var currentCell: Cell = .wall(0)

    private enum Cell: Hashable { case wall(Int), floor, ceiling, reference }

    init(configuration: SelectionConfiguration, requiresHeight: Bool, initialStage: CaptureStage = .room) {
        config = configuration
        self.requiresHeight = requiresHeight
        stage = initialStage
        wallCounts = Array(repeating: 0, count: configuration.yawSectorCount)
    }

    /// Pasa de la etapa de referencia a la de la habitación (solo hacia delante).
    func beginRoomStage() {
        lock.withLock { stage = .room }
    }

    func beginAdditionalPass() {
        lock.withLock {
            passStartCount = accepted
            passCellCounts.removeAll()
            previousPose = nil
            recent.removeAll()
        }
    }

    func evaluate(metadata m: CapturedFrameMetadata, quality q: FrameQuality) -> SelectionDecision {
        lock.withLock {
            let t = m.cameraTransform
            let cell = cell(for: t)
            let zone = Self.label(cell)
            currentCell = cell
            currentZone = zone
            currentYawDegrees = atan2(Double(-t[8]), Double(t[10])) * 180 / .pi

            var linear = 0.0
            var angular = 0.0
            if let prev = previousPose {
                let dt = m.timestamp - prev.timestamp
                if dt > 0 {
                    linear = Self.distance(t, prev.transform) / dt
                    angular = Self.rotationDegrees(t, prev.transform) / dt
                }
            }
            previousPose = (m.timestamp, t)

            let reason = rejection(m, q, cell, linear, angular, t)
            let decision: SelectionDecision
            if let reason {
                rejected += 1
                decision = .rejected(reason, zone: zone)
            } else {
                accepted += 1
                lastAccepted = t
                increment(cell)
                passCellCounts[cell, default: 0] += 1
                decision = .accepted(zone: zone)
            }
            recent.append(reason?.isTooFast ?? false)
            if recent.count > config.recentDecisionWindow { recent.removeFirst() }
            entries.append(SelectionLogEntry(
                timestamp: m.timestamp, accepted: reason == nil, rejectionReason: reason,
                zone: zone, blurVariance: q.blurVariance, meanLuma: q.meanLuma,
                linearSpeed: linear, angularSpeedDegrees: angular))
            return decision
        }
    }

    var snapshot: GuidanceSnapshot {
        lock.withLock {
            let missing = insufficiencies()
            return GuidanceSnapshot(
                instruction: instruction(missing: missing),
                canFinish: missing.isEmpty,
                insufficiencies: missing,
                acceptedCount: accepted,
                rejectedCount: rejected,
                wallSectorCounts: wallCounts,
                floorCount: floorCount,
                ceilingCount: ceilingCount,
                currentZone: currentZone,
                currentYawDegrees: currentYawDegrees,
                cellTarget: config.framesPerCellTarget,
                requiresCeiling: requiresHeight,
                stage: stage,
                referenceCount: referenceCount,
                minReferenceFrames: config.minReferenceFrames,
                maxReferenceFrames: config.maxReferenceFrames,
                canContinueToRoom: stage == .reference && referenceCount >= config.minReferenceFrames)
        }
    }

    var log: SelectionLog {
        lock.withLock {
            SelectionLog(heuristicVersion: Self.heuristicVersion, requiresHeight: requiresHeight,
                         configuration: config, entries: entries)
        }
    }

    // MARK: - Decisión

    private func rejection(_ m: CapturedFrameMetadata, _ q: FrameQuality, _ cell: Cell,
                           _ linear: Double, _ angular: Double, _ t: [Float]) -> RejectionReason? {
        if accepted - passStartCount >= config.maxAcceptedFrames { return .acceptedLimitReached }
        if m.trackingState != "normal" { return .trackingNotNormal }
        if m.imageWidth < config.minImageWidth { return .lowResolution }
        if linear > config.maxLinearSpeed { return .excessiveLinearSpeed }
        if angular > config.maxAngularSpeedDegrees { return .excessiveAngularSpeed }
        if q.blurVariance < config.minBlurVariance { return .blurry }
        if q.meanLuma < config.minMeanLuma { return .underexposed }
        if q.meanLuma > config.maxMeanLuma { return .overexposed }
        if let last = lastAccepted,
           Self.distance(t, last) < config.minTranslation,
           Self.rotationDegrees(t, last) < config.minRotationDegrees {
            return .insufficientSeparation
        }
        if cell == .reference {
            if referenceCount >= config.maxReferenceFrames { return .referenceLimitReached }
        } else if passCellCounts[cell, default: 0] >= config.maxFramesPerCell {
            return .redundantZone
        }
        return nil
    }

    // MARK: - Cobertura y guía

    private func insufficiencies() -> [InsufficiencyReason] {
        var out: [InsufficiencyReason] = []
        if stage == .reference { out.append(.referenceStageActive) }
        if accepted < config.minAcceptedFrames { out.append(.tooFewFrames) }
        for (i, c) in wallCounts.enumerated() where c < config.framesPerCellTarget {
            out.append(.wallSectorUncovered(i))
        }
        if floorCount < config.framesPerCellTarget { out.append(.floorUncovered) }
        if requiresHeight && ceilingCount < config.framesPerCellTarget { out.append(.ceilingUncovered) }
        return out
    }

    private func instruction(missing: [InsufficiencyReason]) -> GuidanceInstruction? {
        if missing.isEmpty { return nil }
        if recent.count >= config.recentDecisionWindow,
           Double(recent.filter { $0 }.count) / Double(recent.count) >= config.recentSlowFraction {
            return .moveSlowlySideways
        }
        if stage == .reference {
            return referenceCount >= config.minReferenceFrames ? .continueToRoom : .captureReferenceMarkers
        }
        let uncoveredWalls = missing.compactMap { r -> Int? in
            if case .wallSectorUncovered(let i) = r { return i } else { return nil }
        }
        if !uncoveredWalls.isEmpty {
            if case .wall(let s) = currentCell, uncoveredWalls.contains(s) {
                return wallCounts[s] == 0 ? .focusCurrentWall : .moveSlowlySideways
            }
            let target = nextSector(after: currentCell, among: uncoveredWalls)
            return wallCounts[target] == 0 ? .turnToNextWall : .revisitUncoveredZone
        }
        if missing.contains(.floorUncovered) { return .coverFloor }
        if missing.contains(.ceilingUncovered) { return .coverCeiling }
        return .moveSlowlySideways   // solo faltan frames totales
    }

    private func nextSector(after cell: Cell, among sectors: [Int]) -> Int {
        let n = config.yawSectorCount
        let start: Int
        if case .wall(let s) = cell { start = s } else { start = 0 }
        for step in 1...n where sectors.contains((start + step) % n) { return (start + step) % n }
        return sectors[0]
    }

    private func cell(for t: [Float]) -> Cell {
        if stage == .reference { return .reference }
        let fx = Double(-t[8]), fy = Double(-t[9]), fz = Double(-t[10])
        let pitch = asin(max(-1, min(1, fy))) * 180 / .pi
        if pitch >= config.ceilingPitchDegrees { return .ceiling }
        if pitch <= config.floorPitchDegrees { return .floor }
        let yaw = atan2(fx, -fz)                       // -π...π
        let fraction = (yaw + .pi) / (2 * .pi)
        let sector = min(config.yawSectorCount - 1, Int(fraction * Double(config.yawSectorCount)))
        return .wall(sector)
    }

    private func increment(_ cell: Cell) {
        switch cell {
        case .wall(let s): wallCounts[s] += 1
        case .floor: floorCount += 1
        case .ceiling: ceilingCount += 1
        case .reference: referenceCount += 1
        }
    }

    private static func label(_ cell: Cell) -> String {
        switch cell {
        case .wall(let s): return "\(CaptureZone.wallPrefix)\(s)"
        case .floor: return CaptureZone.floor
        case .ceiling: return CaptureZone.ceiling
        case .reference: return CaptureZone.reference
        }
    }

    // MARK: - Geometría sobre matrices column-major 4x4

    private static func distance(_ a: [Float], _ b: [Float]) -> Double {
        let dx = Double(a[12] - b[12]), dy = Double(a[13] - b[13]), dz = Double(a[14] - b[14])
        return (dx * dx + dy * dy + dz * dz).squareRoot()
    }

    /// Ángulo entre rotaciones: cos θ = (tr(RaᵀRb) − 1) / 2.
    private static func rotationDegrees(_ a: [Float], _ b: [Float]) -> Double {
        var trace = 0.0
        for col in 0..<3 {
            for row in 0..<3 { trace += Double(a[col * 4 + row]) * Double(b[col * 4 + row]) }
        }
        return acos(max(-1, min(1, (trace - 1) / 2))) * 180 / .pi
    }
}
