import Foundation

/// Cuerpos de petición con claves explícitas (sin depender de la conversión
/// automática, que rompe acrónimos como `IDs`).
private struct CreateScanBody: Encodable {
    let deviceModel: String
    let iosVersion: String
    let deletionPublicKey: String?

    enum CodingKeys: String, CodingKey {
        case deviceModel = "device_model"
        case iosVersion = "ios_version"
        case captureMethod = "capture_method"
        case deletionPublicKey = "deletion_public_key"
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(deviceModel, forKey: .deviceModel)
        try c.encode(iosVersion, forKey: .iosVersion)
        try c.encode("photogrammetry", forKey: .captureMethod)
        try c.encodeIfPresent(deletionPublicKey, forKey: .deletionPublicKey)
    }
}

/// `POST /scans/{id}/process`: solo se envía el modo del modelo (`parameters.model_mode`).
private struct CreateJobBody: Encodable {
    let modelMode: ModelMode
    let alignWalls: Bool

    enum CodingKeys: String, CodingKey {
        case parameters
    }

    private struct Parameters: Encodable {
        let modelMode: String
        let alignWalls: Bool

        enum CodingKeys: String, CodingKey {
            case modelMode = "model_mode"
            case alignWalls = "align_walls"
        }
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(Parameters(modelMode: modelMode.rawValue, alignWalls: alignWalls), forKey: .parameters)
    }
}

private struct BoardBody: Encodable {
    let board: CalibrationBoardDefinition

    enum CodingKeys: String, CodingKey {
        case boardID = "board_id"
        case markerType = "marker_type"
        case dictionary
        case markerIDs = "marker_ids"
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(board.boardID, forKey: .boardID)
        try c.encode(board.markerType, forKey: .markerType)
        try c.encode(board.dictionary, forKey: .dictionary)
        try c.encode(board.markerIDs, forKey: .markerIDs)
    }
}

private struct DimensionsBody: Encodable {
    let dimensions: KnownBoardDimensions

    enum CodingKeys: String, CodingKey {
        case printedMarkerSideM = "printed_marker_side_m"
        case markerSeparationM = "marker_separation_m"
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(dimensions.printedMarkerSideM, forKey: .printedMarkerSideM)
        try c.encode(dimensions.markerSeparationM, forKey: .markerSeparationM)
    }
}

private struct MetricReferenceBody: Encodable {
    let decision: ReferenceDecision
    let board: CalibrationBoardDefinition?
    let dimensions: KnownBoardDimensions?

    enum CodingKeys: String, CodingKey {
        case decision
        case board
        case knownDimensions = "known_dimensions"
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(decision, forKey: .decision)
        if let board { try c.encode(BoardBody(board: board), forKey: .board) }
        if let dimensions { try c.encode(DimensionsBody(dimensions: dimensions), forKey: .knownDimensions) }
    }
}

/// Cuerpo de `POST /scans/{id}/measurement-references` (claves explícitas).
private struct MeasurementReferenceBody: Encodable {
    let measurementID: String
    let mReal: Double
    let note: String?

    enum CodingKeys: String, CodingKey {
        case measurementID = "measurement_id"
        case mReal = "m_real"
        case note
    }
}

extension ScanItAPIClient {
    private func url(_ path: String) -> URL {
        baseURL.appendingPathComponent(path)
    }

    /// Envía la petición y decodifica la respuesta. Cualquier estado fuera de
    /// 2xx llega como `ScanItAPIError.server` con el cuerpo de error del
    /// backend; los fallos de red como `ScanItAPIError.transport`.
    private func perform<T: Decodable & Sendable>(_ request: URLRequest, body: Data? = nil, as type: T.Type,
                                                  session: URLSession) async throws -> T {
        let data: Data
        let response: URLResponse
        do {
            if let body {
                (data, response) = try await session.upload(for: request, from: body)
            } else {
                (data, response) = try await session.data(for: request)
            }
        } catch {
            throw ScanItAPIError.transport(error.localizedDescription)
        }
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        guard (200..<300).contains(status) else {
            throw ScanItAPIError.server(status: status, body: try? decoder.decode(APIErrorBody.self, from: data))
        }
        return try decoder.decode(T.self, from: data)
    }

    private func jsonRequest(_ path: String, method: String, body: Data? = nil) -> URLRequest {
        var request = URLRequest(url: url(path))
        request.httpMethod = method
        if let body {
            request.httpBody = body
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        return request
    }

    /// `POST /scans`.
    func createScan(deviceModel: String, iosVersion: String, deletionPublicKey: String? = nil,
                    session: URLSession = .shared) async throws -> ScanResponse {
        let body = try JSONEncoder().encode(CreateScanBody(deviceModel: deviceModel, iosVersion: iosVersion,
                                                          deletionPublicKey: deletionPublicKey))
        return try await perform(jsonRequest("scans", method: "POST", body: body), as: ScanResponse.self, session: session)
    }

    #if os(iOS)
    private struct DeletedPublication: Decodable, Sendable {
        let publicationStatus: PublicationStatus
    }

    func deletePublication(scanID: String, proof: ScanDeletionSecurity.Proof,
                           session: URLSession = .shared) async throws -> PublicationStatus {
        let body = try JSONEncoder().encode(proof)
        let request = jsonRequest("scans/\(scanID)/publication", method: "DELETE", body: body)
        return try await perform(request, as: DeletedPublication.self, session: session).publicationStatus
    }
    #endif

    /// `PUT /scans/{id}/metric-reference` con la decisión y, si corresponde, la
    /// board y sus medidas reales.
    func putMetricReference(scanID: String, decision: ReferenceDecision, board: CalibrationBoardDefinition?,
                            dimensions: KnownBoardDimensions?, session: URLSession = .shared) async throws -> ScanResponse {
        let body = try JSONEncoder().encode(MetricReferenceBody(decision: decision, board: board, dimensions: dimensions))
        return try await perform(jsonRequest("scans/\(scanID)/metric-reference", method: "PUT", body: body),
                                 as: ScanResponse.self, session: session)
    }

    /// `GET /scans/{id}`. Incluye `received_frame_ids` para reanudar subidas.
    func getScan(scanID: String, session: URLSession = .shared) async throws -> ScanResponse {
        try await perform(jsonRequest("scans/\(scanID)", method: "GET"), as: ScanResponse.self, session: session)
    }

    /// `POST /scans/{id}/frames`. Idempotente: reenviar un frame idéntico lo
    /// devuelve en `already_received` sin duplicarlo.
    func uploadFrames(scanID: String, frames: [UploadFrame], session: URLSession = .shared) async throws -> FrameBatchResponse {
        let multipart = try FrameBatchMultipart(frames: frames)
        var request = URLRequest(url: url("scans/\(scanID)/frames"))
        request.httpMethod = "POST"
        request.setValue(multipart.contentType, forHTTPHeaderField: "Content-Type")
        return try await perform(request, body: multipart.body, as: FrameBatchResponse.self, session: session)
    }

    /// `POST /scans/{id}/process`: crea el job con el modo de modelo elegido y responde `202` de inmediato.
    func createJob(scanID: String, mode: ModelMode = .default, alignWalls: Bool = false,
                   session: URLSession = .shared) async throws -> JobResponse {
        let body = try JSONEncoder().encode(CreateJobBody(modelMode: mode, alignWalls: alignWalls))
        return try await perform(jsonRequest("scans/\(scanID)/process", method: "POST", body: body),
                                 as: JobResponse.self, session: session)
    }

    /// `GET /scans/{id}/jobs/{job_id}`.
    func getJob(scanID: String, jobID: String, session: URLSession = .shared) async throws -> JobResponse {
        try await perform(jsonRequest("scans/\(scanID)/jobs/\(jobID)", method: "GET"), as: JobResponse.self, session: session)
    }

    /// `POST /scans/{id}/measurement-references` (`201`): registra la medida real (`M_real`, en
    /// metros) de una medición. Es una referencia de validación, distinta de la medición que
    /// produce el pipeline. El backend regenera `result.json` y, si está publicado, lo vuelve a subir.
    func addMeasurementReference(scanID: String, measurementID: String, mReal: Double, note: String? = nil,
                                 session: URLSession = .shared) async throws -> MeasurementReferenceResponse {
        let body = try JSONEncoder().encode(MeasurementReferenceBody(measurementID: measurementID, mReal: mReal, note: note))
        return try await perform(jsonRequest("scans/\(scanID)/measurement-references", method: "POST", body: body),
                                 as: MeasurementReferenceResponse.self, session: session)
    }

    /// `GET /scans/{id}/measurements`.
    func getMeasurements(scanID: String, session: URLSession = .shared) async throws -> MeasurementsResponse {
        try await perform(jsonRequest("scans/\(scanID)/measurements", method: "GET"),
                          as: MeasurementsResponse.self, session: session)
    }

    /// `GET /scans/{id}/models`: `404 MODEL_NOT_READY` mientras no haya un job completado.
    func getModels(scanID: String, session: URLSession = .shared) async throws -> ModelsResponse {
        try await perform(jsonRequest("scans/\(scanID)/models", method: "GET"), as: ModelsResponse.self, session: session)
    }
}
