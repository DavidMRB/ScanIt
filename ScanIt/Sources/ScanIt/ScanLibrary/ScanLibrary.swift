import Foundation
import Observation

struct SavedScan: Codable, Equatable, Identifiable, Sendable {
    let id: UUID
    let scanID: String
    let serverURL: URL
    let createdAt: Date
    var name: String?
    var jobID: String
    var processingStatus: ProcessingStatus
    var publicationStatus: PublicationStatus
    var deletionPublicKey: String?

    private enum CodingKeys: String, CodingKey {
        case id, name, scanID = "scan_id", serverURL = "server_url", createdAt = "created_at"
        case jobID = "job_id", processingStatus = "processing_status", publicationStatus = "publication_status"
        case deletionPublicKey = "deletion_public_key"
    }

    var title: String {
        name ?? "Escaneo del \(createdAt.formatted(date: .abbreviated, time: .shortened))"
    }

    var canOpen: Bool { processingStatus == .completed && publicationStatus == .published }
}

@MainActor
@Observable
final class ScanLibrary {
    enum Thumbnail: String {
        case capture, model
    }

    enum StorageError: LocalizedError {
        case unreadable, invalidName, invalidThumbnail

        var errorDescription: String? {
            switch self {
            case .unreadable: return "No se pudo leer el historial de escaneos."
            case .invalidName: return "Escribe un nombre de 1 a 80 caracteres."
            case .invalidThumbnail: return "La miniatura es demasiado grande o está vacía."
            }
        }
    }

    static let maximumNameLength = 80
    nonisolated static let maximumThumbnailBytes = 256 * 1024

    private(set) var scans: [SavedScan] = []
    private(set) var loadError: String?
    private var thumbnails: [UUID: Thumbnail] = [:]
    private let directory: URL
    private var indexURL: URL { directory.appendingPathComponent("scans.json") }

    init(directory: URL = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("ScanIt/ScanLibrary", isDirectory: true)) {
        self.directory = directory
        do {
            scans = try JSONDecoder().decode([SavedScan].self, from: Data(contentsOf: indexURL))
            for scan in scans {
                for type in [Thumbnail.model, .capture] where FileManager.default.fileExists(atPath: thumbnailPath(scan.id, type).path) {
                    thumbnails[scan.id] = type
                    break
                }
            }
        } catch let error as CocoaError where error.code == .fileReadNoSuchFile {
            // La biblioteca aún está vacía en una instalación nueva.
        } catch {
            loadError = StorageError.unreadable.localizedDescription
        }
    }

    func scan(_ id: UUID?) -> SavedScan? {
        scans.first { $0.id == id }
    }

    @discardableResult
    func recordJob(scanID: String, serverURL: URL, jobID: String, status: ProcessingStatus,
                   deletionPublicKey: String? = nil) throws -> UUID {
        var updated = scans
        if let index = updated.firstIndex(where: { $0.scanID == scanID && $0.serverURL == serverURL }) {
            var entry = updated[index]
            if entry.jobID != jobID {
                entry.jobID = jobID
                entry.publicationStatus = .notPublished
            }
            entry.processingStatus = status
            if let deletionPublicKey { entry.deletionPublicKey = deletionPublicKey }
            if entry != updated[index] {
                updated[index] = entry
                try save(updated)
            }
            return entry.id
        }
        let entry = SavedScan(id: UUID(), scanID: scanID, serverURL: serverURL, createdAt: Date(),
                              jobID: jobID, processingStatus: status, publicationStatus: .notPublished,
                              deletionPublicKey: deletionPublicKey)
        updated.insert(entry, at: 0)
        try save(updated)
        return entry.id
    }

    func updateStatus(id: UUID, jobID: String, processing: ProcessingStatus,
                      publication: PublicationStatus? = nil) throws {
        guard let index = scans.firstIndex(where: { $0.id == id && $0.jobID == jobID }) else { return }
        var updated = scans
        updated[index].processingStatus = processing
        if let publication { updated[index].publicationStatus = publication }
        if updated[index] != scans[index] { try save(updated) }
    }

    func rename(_ id: UUID, to text: String) throws {
        let name = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard (1...Self.maximumNameLength).contains(name.count) else { throw StorageError.invalidName }
        guard let index = scans.firstIndex(where: { $0.id == id }) else { return }
        var updated = scans
        updated[index].name = name
        try save(updated)
    }

    func thumbnailURL(for id: UUID) -> URL? {
        thumbnails[id].map { thumbnailPath(id, $0) }
    }

    func hasModelThumbnail(for id: UUID) -> Bool { thumbnails[id] == .model }

    func storeThumbnail(_ data: Data, for id: UUID, kind: Thumbnail) throws {
        guard !data.isEmpty, data.count <= Self.maximumThumbnailBytes else { throw StorageError.invalidThumbnail }
        guard self.scan(id) != nil, thumbnails[id] != .model else { return }
        try data.write(to: thumbnailPath(id, kind), options: .atomic)
        thumbnails[id] = kind
    }

    private func thumbnailPath(_ id: UUID, _ kind: Thumbnail) -> URL {
        directory.appendingPathComponent("\(id.uuidString)-\(kind.rawValue).jpg")
    }

    private func save(_ updated: [SavedScan]) throws {
        guard loadError == nil else { throw StorageError.unreadable }
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        try JSONEncoder().encode(updated).write(to: indexURL, options: .atomic)
        scans = updated
    }
}
