import Foundation

/// Almacén temporal de frames aceptados en `temporaryDirectory`. Escribe en
/// el hilo que lo llama (nunca el principal) y solo toma un lock para
/// actualizar la lista, por lo que no bloquea la `ARSession`.
final class CandidateFrameStore: @unchecked Sendable {
    let directory: URL
    private let lock = NSLock()
    private var frames: [CandidateFrame] = []

    init() throws {
        directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("scanit-candidates", isDirectory: true)
            .appendingPathComponent(UUID().uuidString, isDirectory: true)
        do {
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        } catch {
            throw CaptureError.storageUnavailable(error.localizedDescription)
        }
    }

    var count: Int { lock.withLock { frames.count } }
    var candidates: [CandidateFrame] { lock.withLock { frames } }

    /// URL donde debe escribirse la imagen del frame.
    func imageURL(for frameID: UUID) -> URL {
        directory.appendingPathComponent("\(frameID.uuidString).jpg")
    }

    func add(_ frame: CandidateFrame) {
        lock.withLock { frames.append(frame) }
    }

    /// Registro de la heurística de selección junto a las imágenes.
    func writeSelectionLog(_ log: SelectionLog) throws {
        let encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        try encoder.encode(log).write(to: directory.appendingPathComponent("selection-log.json"))
    }

    func removeAll() {
        lock.withLock { frames.removeAll() }
        try? FileManager.default.removeItem(at: directory)
    }
}
