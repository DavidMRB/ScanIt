import Foundation

/// Respuesta de `POST /scans/{scan_id}/metric-reference/check` (Task 006b).
/// El backend decide si la referencia basta; la app solo la muestra.
struct ReferenceCheckResponse: Decodable, Sendable, Equatable {
    struct Marker: Decodable, Sendable, Equatable {
        let markerId: Int
        let observationCount: Int
        let frameCount: Int
        let viewAngleSpreadDeg: Double?
        let positionRmsM: Double?
    }

    struct Reason: Decodable, Sendable, Equatable {
        let code: String
        let message: String
        let markerId: Int?
    }

    struct ScaleEvidence: Decodable, Sendable, Equatable {
        let knownSeparationM: Double
        let estimatedSeparationM: Double?
        let relativeDifference: Double?
        let consistent: Bool?
    }

    let scanId: String
    /// `true`: se puede cerrar el escaneo con la referencia.
    let sufficient: Bool
    let calibrationStatus: CalibrationStatus
    let scaleSource: ScaleSource
    let metricStatus: MetricStatus
    let framesChecked: Int
    let framesWithDetections: Int
    let markers: [Marker]
    let scaleEvidence: ScaleEvidence
    let reasons: [Reason]
}

private struct ReferenceCheckBody: Encodable {
    let frameIds: [String]?
}

extension ScanItAPIClient {
    /// Pide al backend comprobar la referencia sobre frames ya subidos. Sin
    /// `frameIDs` el backend elige un subconjunto repartido por timestamp.
    /// Los errores del backend llegan como `ScanItAPIError.server`.
    func checkMetricReference(scanID: String, frameIDs: [String]? = nil,
                              session: URLSession = .shared) async throws -> ReferenceCheckResponse {
        var request = URLRequest(url: baseURL.appendingPathComponent("scans/\(scanID)/metric-reference/check"))
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        let encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        request.httpBody = try encoder.encode(ReferenceCheckBody(frameIds: frameIDs))

        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await session.data(for: request)
        } catch {
            throw ScanItAPIError.transport(error.localizedDescription)
        }
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        guard (200..<300).contains(status) else {
            throw ScanItAPIError.server(status: status, body: try? decoder.decode(APIErrorBody.self, from: data))
        }
        return try decoder.decode(ReferenceCheckResponse.self, from: data)
    }
}
