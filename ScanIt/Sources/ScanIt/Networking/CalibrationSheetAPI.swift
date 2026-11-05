import Foundation

/// Papel de la hoja imprimible (`paper` de `GET /calibration-board/sheet.pdf`).
enum SheetPaper: String, CaseIterable, Sendable, Identifiable {
    case letter
    case a4

    var id: String { rawValue }

    var displayName: String {
        switch self {
        case .letter: return "Carta"
        case .a4: return "A4"
        }
    }
}

extension ScanItAPIClient {
    /// Descarga la hoja imprimible de la ScanIt Calibration Board (un marcador por
    /// página, a tamaño real) y la guarda en un archivo temporal para compartirla o
    /// imprimirla. El lado va en metros, la unidad de la API. Errores explícitos:
    /// `ScanItAPIError.server` con el cuerpo del backend o `.transport`.
    func downloadCalibrationSheet(markerSideM: Double, paper: SheetPaper,
                                  session: URLSession = .shared) async throws -> URL {
        guard var components = URLComponents(url: baseURL.appendingPathComponent("calibration-board/sheet.pdf"),
                                             resolvingAgainstBaseURL: false) else {
            throw ScanItAPIError.invalidBaseURL(baseURL.absoluteString)
        }
        components.queryItems = [
            URLQueryItem(name: "marker_side_m", value: String(format: "%.4f", markerSideM)),
            URLQueryItem(name: "paper", value: paper.rawValue),
        ]
        guard let url = components.url else { throw ScanItAPIError.invalidBaseURL(baseURL.absoluteString) }

        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await session.data(from: url)
        } catch {
            throw ScanItAPIError.transport(error.localizedDescription)
        }
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(status) else {
            let decoder = JSONDecoder()
            decoder.keyDecodingStrategy = .convertFromSnakeCase
            throw ScanItAPIError.server(status: status, body: try? decoder.decode(APIErrorBody.self, from: data))
        }
        let filename = response.suggestedFilename.flatMap { $0.hasSuffix(".pdf") ? $0 : nil } ?? "scanit-aruco.pdf"
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent("scanit-sheets", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let file = directory.appendingPathComponent(filename)
        try data.write(to: file, options: .atomic)
        return file
    }
}
