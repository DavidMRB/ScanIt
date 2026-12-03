import Foundation

/// Valores ajustables de la subida y el seguimiento (regla 7 de
/// `docs/MVP-SCOPE.md`). Son supuestos iniciales.
struct UploadConfiguration: Sendable {
    /// Frames por petición. El backend admite 20 (`max_frames_per_batch`).
    var batchSize = 10
    /// Frames que se suben antes de cerrar para la comprobación previa de la
    /// referencia. El backend admite 60 (`check_max_frames`).
    var referenceCheckFrameCount = 40
    /// Segundos entre consultas del job.
    var pollIntervalSeconds = 2.0
}

/// Decisiones puras de subida: qué frames, en qué orden y en qué lotes.
/// Sin red ni disco, para poder razonar sobre la reanudación.
enum UploadPlanner {
    /// Subconjunto repartido uniformemente por timestamp para la comprobación
    /// previa. Si hay menos frames que `count`, devuelve todos.
    static func referenceCheckSubset(_ frames: [CandidateFrame], count: Int) -> [CandidateFrame] {
        let ordered = frames.sorted { $0.metadata.timestamp < $1.metadata.timestamp }
        guard count > 0, ordered.count > count else { return count > 0 ? ordered : [] }
        return (0..<count).map { ordered[$0 * ordered.count / count] }
    }

    /// Frames para la comprobación previa de la referencia: primero los de la
    /// etapa de marcadores (zona `reference`), que son los que deben mostrarlos;
    /// el resto del cupo se reparte por timestamp entre los demás frames, donde
    /// los marcadores también pueden aparecer. Devuelve el orden de captura.
    static func referenceCheckFrames(_ frames: [CandidateFrame], count: Int) -> [CandidateFrame] {
        let reference = frames.filter { $0.zone == CaptureZone.reference }
        let chosen = referenceCheckSubset(reference, count: count)
        let others = frames.filter { $0.zone != CaptureZone.reference }
        let fill = referenceCheckSubset(others, count: max(0, count - chosen.count))
        return (chosen + fill).sorted { $0.metadata.timestamp < $1.metadata.timestamp }
    }

    /// Frames pendientes (los que el backend aún no tiene) en lotes, en orden de
    /// captura. Un reintento tras un fallo de red pasa aquí los
    /// `received_frame_ids` del backend, así que no se reenvía nada ya recibido.
    static func pendingBatches(_ frames: [CandidateFrame], received: Set<String>, batchSize: Int) -> [[CandidateFrame]] {
        precondition(batchSize > 0)
        let pending = frames
            .sorted { $0.metadata.timestamp < $1.metadata.timestamp }
            .filter { !received.contains($0.metadata.frameID.uuidString) }
        return stride(from: 0, to: pending.count, by: batchSize).map {
            Array(pending[$0..<min($0 + batchSize, pending.count)])
        }
    }
}

/// Identificación del dispositivo para `POST /scans`.
enum DeviceInfo {
    /// Identificador de hardware, p. ej. `iPhone14,7`.
    static var modelIdentifier: String {
        var system = utsname()
        uname(&system)
        return withUnsafeBytes(of: &system.machine) { buffer in
            String(decoding: buffer.prefix { $0 != 0 }, as: UTF8.self)
        }
    }

    /// `17.5` o `17.5.1`.
    static var systemVersion: String {
        let v = ProcessInfo.processInfo.operatingSystemVersion
        return v.patchVersion == 0 ? "\(v.majorVersion).\(v.minorVersion)"
                                   : "\(v.majorVersion).\(v.minorVersion).\(v.patchVersion)"
    }
}
