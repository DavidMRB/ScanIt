import Foundation

/// Almacén temporal de frames candidatos en `temporaryDirectory`. Escribe en
/// el hilo que lo llama (nunca el principal) y solo toma un lock para
/// actualizar la lista, por lo que no bloquea la `ARSession`.
final class CandidateFrameStore: @unchecked Sendable {
    let directory: URL
    private let maxStored: Int
    private let lock = NSLock()
    private var frames: [CandidateFrame] = []
    private var rejected = 0

    init(maxStored: Int) throws {
        self.maxStored = maxStored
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
    /// Candidatos rechazados por haber alcanzado `maxStored`.
    var rejectedCount: Int { lock.withLock { rejected } }
    var candidates: [CandidateFrame] { lock.withLock { frames } }

    /// URL donde debe escribirse la imagen del frame.
    func imageURL(for frameID: UUID) -> URL {
        directory.appendingPathComponent("\(frameID.uuidString).jpg")
    }

    /// `false` si el almacén está lleno; el llamador debe borrar el archivo.
    func add(_ frame: CandidateFrame) -> Bool {
        lock.withLock {
            guard frames.count < maxStored else {
                rejected += 1
                return false
            }
            frames.append(frame)
            return true
        }
    }

    func removeAll() {
        lock.withLock {
            frames.removeAll()
            rejected = 0
        }
        try? FileManager.default.removeItem(at: directory)
    }
}
