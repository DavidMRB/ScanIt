import Foundation
import Observation

/// Fallo explícito del flujo de envío. `retryable` solo es `true` para fallos de
/// red: reintentar reanuda desde donde quedó, sin duplicar frames ni jobs.
struct FlowFailure: Equatable, Sendable {
    let message: String
    let retryable: Bool
    var canContinueCapture = false
}

/// Etapas del flujo entre el final de la captura y el resultado. Separa lo que
/// ocurre en la app (subida) de lo que ocurre en el backend (procesamiento).
enum FlowStep: Equatable {
    case idle
    /// Crea el escaneo y registra la decisión sobre la referencia.
    case preparing
    case uploadingCheckSubset
    /// La comprobación previa dijo que la referencia no basta; decide el usuario.
    case referenceReview(ReferenceCheckResponse)
    case uploading
    case startingJob
    case processing
    case finished
    case failed(FlowFailure)
}

/// Orquesta la Task 006d: comprobación previa de la referencia (006b), subida
/// reanudable por lotes, creación del job y consulta periódica. No ejecuta
/// procesamiento pesado ni guarda credenciales.
///
/// Reanudación: cada paso es idempotente. `retry()` vuelve a ejecutar el flujo
/// y el estado del backend decide qué falta: `received_frame_ids` indica los
/// frames ya subidos y `latest_job` evita crear un segundo job.
@MainActor
@Observable
final class ScanProcessingFlow {
    typealias ClientProvider = @MainActor () throws -> ScanItAPIClient

    private(set) var step: FlowStep = .idle
    private(set) var scanID: String?
    private(set) var scanServerURL: URL?
    private(set) var savedScanID: UUID?
    private(set) var libraryWarning: String?
    private(set) var uploadedCount = 0
    private(set) var totalCount = 0
    private(set) var checkResult: ReferenceCheckResponse?
    private(set) var job: JobResponse?
    private(set) var scan: ScanResponse?
    private(set) var measurements: MeasurementsResponse?
    private(set) var models: ModelsResponse?
    /// Medición cuyo `M_real` se está enviando (Task 016).
    private(set) var registeringMeasurementID: String?

    let configuration: UploadConfiguration
    let library: ScanLibrary
    @ObservationIgnored private let makeClient: ClientProvider
    @ObservationIgnored private var task: Task<Void, Never>?
    @ObservationIgnored private var frames: [CandidateFrame] = []
    @ObservationIgnored private var decision: ReferenceDecision?
    @ObservationIgnored private var board: CalibrationBoardDefinition?
    @ObservationIgnored private var dimensions: KnownBoardDimensions?
    @ObservationIgnored private var referenceSent = false
    @ObservationIgnored private var checkAccepted = false
    @ObservationIgnored private var jobID: String?
    @ObservationIgnored private var failedJobBeingReplaced: String?
    @ObservationIgnored private var deletionPublicKey: String?
    private(set) var modelMode: ModelMode = .default
    private(set) var roomShape: RoomShape = .auto

    var captureNeedsMoreFrames: Bool {
        guard case .failed(let failure) = step else { return false }
        return failure.canContinueCapture
    }

    init(configuration: UploadConfiguration = UploadConfiguration(), library: ScanLibrary = ScanLibrary(),
         makeClient: @escaping ClientProvider = { try ScanItAPIClient() }) {
        self.configuration = configuration
        self.library = library
        self.makeClient = makeClient
    }

    /// Inicia el envío de los frames aceptados con la referencia elegida y el modo de modelo pedido.
    func start(frames: [CandidateFrame], reference: MetricReference, mode: ModelMode = .default,
               roomShape: RoomShape = .auto) {
        if captureNeedsMoreFrames {
            guard frames.count > totalCount else { return }
            failedJobBeingReplaced = jobID
            jobID = nil
            job = nil
            step = .uploading
        } else {
            reset()
            decision = reference.decision
            board = reference.decision == .useReference ? reference.board : nil
            dimensions = reference.dimensions
        }
        modelMode = mode
        self.roomShape = roomShape
        self.frames = frames
        totalCount = frames.count
        launch()
    }

    /// Reanuda tras un fallo de red.
    func retry() {
        guard case .failed(let failure) = step, failure.retryable else { return }
        launch()
    }

    /// Tras una comprobación insuficiente: continuar sin referencia validada.
    /// El backend dejará el escaneo `UNCALIBRATED` o con escala aproximada.
    func continueWithoutValidatedReference() {
        guard case .referenceReview = step else { return }
        checkAccepted = true
        launch()
    }

    /// Registra el `M_real` (metros) de una medición del escaneo terminado y vuelve a pedir las
    /// mediciones, que ya traen el error calculado por el backend. Requiere el backend en la red
    /// local (no hay escritura desde el visor). Devuelve un mensaje de error o `nil` si salió bien.
    func registerMReal(measurementID: String, meters: Double) async -> String? {
        guard let scanID, step == .finished else { return "El escaneo todavía no ha terminado de procesarse." }
        registeringMeasurementID = measurementID
        defer { registeringMeasurementID = nil }
        do {
            let client = try scanClient()
            _ = try await client.addMeasurementReference(scanID: scanID, measurementID: measurementID, mReal: meters)
            measurements = try await client.getMeasurements(scanID: scanID)
            return nil
        } catch {
            return Self.failure(for: error).message
        }
    }

    /// Descarta el estado local. Un escaneo ya creado en el backend queda
    /// huérfano: repetir el recorrido exige un `scan_id` nuevo, porque el mundo
    /// de ARKit se reinicia en cada sesión.
    func reset() {
        task?.cancel()
        task = nil
        step = .idle
        scanID = nil
        scanServerURL = nil
        savedScanID = nil
        libraryWarning = nil
        uploadedCount = 0
        totalCount = 0
        checkResult = nil
        job = nil
        scan = nil
        measurements = nil
        models = nil
        frames = []
        decision = nil
        board = nil
        dimensions = nil
        referenceSent = false
        checkAccepted = false
        jobID = nil
        failedJobBeingReplaced = nil
        deletionPublicKey = nil
        modelMode = .default
        roomShape = .auto
    }

    private func launch() {
        task?.cancel()
        task = Task { [weak self] in
            guard let self else { return }
            do {
                try await self.execute()
            } catch is CancellationError {
                // Cancelado por `reset()` o por un nuevo `launch()`.
            } catch {
                if Task.isCancelled { return }
                self.step = .failed(Self.failure(for: error))
            }
        }
    }

    private func execute() async throws {
        guard let decision else {
            step = .failed(FlowFailure(message: "Falta la decisión sobre la referencia métrica.", retryable: false))
            return
        }
        let client = try scanClient()

        if scanID == nil {
            step = .preparing
            #if os(iOS)
            deletionPublicKey = try ScanDeletionSecurity.publicKeyForNewScan()
            #endif
            let created = try await client.createScan(deviceModel: DeviceInfo.modelIdentifier,
                                                      iosVersion: DeviceInfo.systemVersion,
                                                      deletionPublicKey: deletionPublicKey)
            scanID = created.scanId
            scanServerURL = client.baseURL
        }
        guard let scanID else { return }
        if !referenceSent {
            step = .preparing
            _ = try await client.putMetricReference(scanID: scanID, decision: decision, board: board,
                                                    dimensions: dimensions)
            referenceSent = true
        }

        // Comprobación previa (006b): se sube un subconjunto y el backend dice si
        // la referencia aparece lo bastante. La app no detecta marcadores.
        if decision == .useReference && !checkAccepted {
            step = .uploadingCheckSubset
            let subset = UploadPlanner.referenceCheckFrames(frames, count: configuration.referenceCheckFrameCount)
            try await upload(subset, client: client, scanID: scanID)
            let result = try await client.checkMetricReference(
                scanID: scanID, frameIDs: subset.map { $0.metadata.frameID.uuidString })
            checkResult = result
            guard result.sufficient else {
                step = .referenceReview(result)
                return
            }
            checkAccepted = true
        }

        step = .uploading
        try await upload(frames, client: client, scanID: scanID)

        if jobID == nil {
            step = .startingJob
            // Si una creación anterior llegó al backend pero su respuesta se perdió,
            // se reutiliza ese job en vez de provocar `JOB_ALREADY_EXISTS`.
            if let existing = try await client.getScan(scanID: scanID).latestJob,
               existing.jobId != failedJobBeingReplaced {
                jobID = existing.jobId
                saveAcceptedJob(scanID: scanID, jobID: existing.jobId, status: existing.processingStatus, serverURL: client.baseURL)
            } else {
                let created = try await client.createJob(scanID: scanID, mode: modelMode, roomShape: roomShape)
                job = created
                jobID = created.jobId
                saveAcceptedJob(scanID: scanID, jobID: created.jobId, status: created.processingStatus, serverURL: client.baseURL)
            }
        }
        guard let jobID else { return }
        step = .processing
        await saveCaptureThumbnail()
        try Task.checkCancellation()
        try await track(client: client, scanID: scanID, jobID: jobID)
    }

    private func scanClient() throws -> ScanItAPIClient {
        if let scanServerURL { return try ScanItAPIClient(baseURLString: scanServerURL.absoluteString) }
        return try makeClient()
    }

    private func saveAcceptedJob(scanID: String, jobID: String, status: ProcessingStatus, serverURL: URL) {
        do {
            savedScanID = try library.recordJob(scanID: scanID, serverURL: serverURL, jobID: jobID,
                                                status: status, deletionPublicKey: deletionPublicKey)
            libraryWarning = nil
        } catch {
            libraryWarning = "No se pudo guardar el historial local. Código: \(scanID)."
        }
    }

    private func saveCaptureThumbnail() async {
        guard let savedScanID, library.thumbnailURL(for: savedScanID) == nil else { return }
        let walls = frames.filter { $0.zone.hasPrefix(CaptureZone.wallPrefix) }
        let candidates = walls.isEmpty ? frames : walls
        guard !candidates.isEmpty else { return }
        let url = candidates[candidates.count / 2].imageURL
        do {
            let data = try await Task.detached(priority: .utility) { try ScanThumbnail.fromPhoto(url) }.value
            try library.storeThumbnail(data, for: savedScanID, kind: .capture)
        } catch {
            if self.savedScanID == savedScanID {
                libraryWarning = "El código del escaneo está guardado. No se pudo guardar la foto de portada."
            }
        }
    }

    private func saveFinalStatus(_ current: JobResponse, publication: PublicationStatus? = nil) {
        guard let savedScanID else { return }
        do {
            try library.updateStatus(id: savedScanID, jobID: current.jobId,
                                     processing: current.processingStatus, publication: publication)
        } catch {
            libraryWarning = "No se pudo actualizar el estado en el historial local."
        }
    }

    /// Sube los frames que el backend aún no tiene. El backend es idempotente y
    /// `received_frame_ids` evita reenviar lo ya recibido tras un corte de red.
    private func upload(_ subset: [CandidateFrame], client: ScanItAPIClient, scanID: String) async throws {
        let received = Set(try await client.getScan(scanID: scanID).receivedFrameIds)
        uploadedCount = frames.filter { received.contains($0.metadata.frameID.uuidString) }.count
        for batch in UploadPlanner.pendingBatches(subset, received: received, batchSize: configuration.batchSize) {
            try Task.checkCancellation()
            let response = try await Self.uploadBatch(batch, client: client, scanID: scanID)
            uploadedCount += response.accepted.count
        }
    }

    /// Lee los JPEG y sube el lote fuera del hilo principal.
    private nonisolated static func uploadBatch(_ batch: [CandidateFrame], client: ScanItAPIClient,
                                                scanID: String) async throws -> FrameBatchResponse {
        let prepared = try batch.map(UploadFrame.init(frame:))
        return try await client.uploadFrames(scanID: scanID, frames: prepared)
    }

    private func track(client: ScanItAPIClient, scanID: String, jobID: String) async throws {
        while true {
            let current = try await client.getJob(scanID: scanID, jobID: jobID)
            job = current
            switch current.processingStatus {
            case .completed:
                saveFinalStatus(current)
                scan = try await client.getScan(scanID: scanID)
                saveFinalStatus(current, publication: scan?.publicationStatus)
                measurements = try await client.getMeasurements(scanID: scanID)
                models = try await client.getModels(scanID: scanID)
                step = .finished
                return
            case .failed:
                saveFinalStatus(current)
                step = .failed(FlowFailure(message: Self.describe(job: current), retryable: false,
                                           canContinueCapture: Self.canContinueCapture(after: current)))
                return
            default:
                try await Task.sleep(for: .seconds(configuration.pollIntervalSeconds))
            }
        }
    }

    // MARK: - Mensajes de error

    private static func canContinueCapture(after job: JobResponse) -> Bool {
        guard let code = job.error?.errorCode else { return false }
        switch code {
        case "SFM_NO_MODEL", "SFM_TOO_FEW_REGISTERED_IMAGES", "GRAVITY_NOT_ESTIMABLE", "GRAVITY_INCONSISTENT":
            return true
        default:
            return false
        }
    }

    private static func describe(job: JobResponse) -> String {
        guard let error = job.error else { return "El procesamiento falló sin detalle del backend." }
        return "\(error.errorCode): \(error.message)"
    }

    static func failure(for error: Error) -> FlowFailure {
        switch error {
        case let error as ScanItAPIError:
            switch error {
            case .missingBaseURL:
                return FlowFailure(message: "Falta SCANIT_API_BASE_URL en el Info.plist (dirección del backend local).",
                                   retryable: false)
            case .invalidBaseURL(let value):
                return FlowFailure(message: "SCANIT_API_BASE_URL no es una URL válida: \(value)", retryable: false)
            case .server(let status, let body):
                let text = body.map { "\($0.errorCode): \($0.message)" } ?? "el backend respondió \(status) sin detalle"
                return FlowFailure(message: text, retryable: false)
            case .transport(let message):
                return FlowFailure(message: "Sin conexión con el backend: \(message). Comprueba que el iPhone y el PC "
                                   + "están en la misma red, que el backend se lanzó con SCANIT_HOST=0.0.0.0 y que la "
                                   + "IP de SCANIT_API_BASE_URL es la del adaptador conectado del PC "
                                   + "(docs/development-environment.md).", retryable: true)
            case .notImplemented:
                return FlowFailure(message: "Operación no implementada.", retryable: false)
            }
        case let error as FrameUploadError:
            return FlowFailure(message: "No se pudo preparar un frame: \(error)", retryable: false)
        case let error as DecodingError:
            return FlowFailure(message: "Respuesta del backend no válida: \(error)", retryable: false)
        default:
            return FlowFailure(message: error.localizedDescription, retryable: false)
        }
    }
}
