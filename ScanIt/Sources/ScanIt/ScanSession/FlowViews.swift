import SwiftUI

/// Subida (fase `upload`): comprobación previa de la referencia y envío por
/// lotes. Un fallo de red permite reanudar sin duplicar frames.
struct UploadView: View {
    let flow: ScanProcessingFlow
    let onRepeatCapture: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Subida").font(.title2)
            switch flow.step {
            case .referenceReview(let result):
                ReferenceCheckResultView(result: result)
                Text("Los marcadores no aparecieron lo suficiente. Lo recomendable es repetir el recorrido; si continúas, el modelo se generará sin escala validada.")
                    .font(.footnote)
                    .foregroundStyle(.orange)
                Button("Repetir el recorrido", action: onRepeatCapture)
                    .buttonStyle(.borderedProminent)
                Button("Continuar sin escala validada") { flow.continueWithoutValidatedReference() }
                    .buttonStyle(.bordered)
            case .failed(let failure):
                FlowFailureView(failure: failure, onRetry: { flow.retry() }, onRepeatCapture: onRepeatCapture)
            default:
                ProgressView(value: Double(flow.uploadedCount), total: Double(max(flow.totalCount, 1)))
                Text(stepText)
                Text("Frames subidos: \(flow.uploadedCount) de \(flow.totalCount)")
                    .font(.footnote.monospaced())
                if let result = flow.checkResult, result.sufficient {
                    Text("Referencia suficiente: \(result.framesWithDetections) frames con marcadores.")
                        .font(.footnote)
                }
            }
        }
        .padding()
    }

    private var stepText: String {
        switch flow.step {
        case .preparing: return "Creando el escaneo en el backend…"
        case .uploadingCheckSubset: return "Subiendo frames para comprobar la referencia…"
        case .uploading: return "Subiendo frames…"
        case .startingJob: return "Creando el job de procesamiento…"
        default: return ""
        }
    }
}

/// Procesamiento en el backend (fase `processing`). Distingue la subida (ya
/// terminada) del trabajo del backend y de la publicación.
struct ProcessingView: View {
    let flow: ScanProcessingFlow
    let onRepeatCapture: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Procesamiento").font(.title2)
            Text("Subida completada. El backend reconstruye el modelo; puede tardar varios minutos.")
                .font(.footnote)
            if case .failed(let failure) = flow.step {
                FlowFailureView(failure: failure, onRetry: { flow.retry() }, onRepeatCapture: onRepeatCapture)
                if let log = flow.job?.log, !log.isEmpty {
                    ScrollView { Text(String(log.suffix(1500))).font(.caption2.monospaced()) }
                        .frame(maxHeight: 160)
                }
            } else {
                ProgressView()
                Text(flow.job.map { $0.processingStatus.displayLabel } ?? "Esperando al backend…")
                if let stage = flow.job?.stage {
                    Text("Etapa: \(stage)").font(.footnote.monospaced())
                }
            }
        }
        .padding()
    }
}

/// Error explícito con las acciones que correspondan.
struct FlowFailureView: View {
    let failure: FlowFailure
    let onRetry: () -> Void
    let onRepeatCapture: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Error").font(.headline).foregroundStyle(.red)
            Text(failure.message)
            if failure.retryable {
                Button("Reintentar (reanuda la subida)", action: onRetry)
                    .buttonStyle(.borderedProminent)
            }
            Button("Empezar de nuevo", action: onRepeatCapture)
                .buttonStyle(.bordered)
        }
    }
}

/// Resultado (fase `result`): estado métrico, publicación y mediciones con su
/// etiqueta. Una escala no validada nunca se presenta como validada.
struct ResultView: View {
    let flow: ScanProcessingFlow
    let onFinish: () -> Void

    #if os(iOS)
    @State private var viewerConfiguration: ViewerConfiguration?
    @State private var viewerError: String?
    #endif

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Text("Resultado").font(.title2)
                if let response = flow.measurements {
                    MetricStatusBadge(status: response.metricStatus, calibration: response.calibrationStatus)
                    if let check = flow.checkResult, !check.sufficient {
                        Text("Continuaste tras una comprobación previa insuficiente: la escala no se considera validada.")
                            .font(.footnote)
                            .foregroundStyle(.orange)
                    }
                    if let models = flow.models {
                        Text("Publicación: \(Self.publicationText(models.publicationStatus))")
                            .font(.footnote)
                    }
                    if response.measurements.isEmpty {
                        Text("El backend no devolvió mediciones.").foregroundStyle(.secondary)
                    }
                    ForEach(response.measurements, id: \.measurementId) { measurement in
                        MeasurementRow(measurement: measurement) { id, meters in
                            await flow.registerMReal(measurementID: id, meters: meters)
                        }
                    }
                } else {
                    Text("Sin resultado disponible.").foregroundStyle(.secondary)
                }
                modelSection
                Button("Nuevo escaneo", action: onFinish)
                    .buttonStyle(.borderedProminent)
            }
            .padding()
        }
        #if os(iOS)
        .fullScreenCover(item: $viewerConfiguration) { configuration in
            ViewerScreen(configuration: configuration) { viewerConfiguration = nil }
        }
        #endif
    }

    /// Visor 3D (Task 014): solo si el modelo está publicado en R2. La app no maneja URLs ni
    /// claves: el visor web pide URLs prefirmadas al backend.
    @ViewBuilder
    private var modelSection: some View {
        if flow.models?.publicationStatus == .published, flow.scanID != nil {
            #if os(iOS)
            Button("Ver modelo 3D", action: openViewer)
                .buttonStyle(.bordered)
            if let viewerError {
                Text(viewerError).font(.footnote).foregroundStyle(.red)
            }
            #endif
        } else {
            Text("El modelo 3D no se puede abrir: todavía no está publicado en el almacenamiento (R2).")
                .font(.footnote)
                .foregroundStyle(.secondary)
        }
    }

    #if os(iOS)
    private func openViewer() {
        viewerError = nil
        guard let scanID = flow.scanID else { return }
        do {
            viewerConfiguration = try ViewerConfiguration(apiBaseURL: try ScanItAPIClient().baseURL, scanID: scanID)
        } catch ScanItAPIError.missingBaseURL {
            viewerError = "Falta SCANIT_API_BASE_URL en el Info.plist (dirección del backend)."
        } catch {
            viewerError = "No se pudo abrir el visor: \(error)"
        }
    }
    #endif

    private static func publicationText(_ status: PublicationStatus) -> String {
        switch status {
        case .notPublished: return "sin publicar"
        case .published: return "publicado"
        case .failed: return "falló la publicación"
        }
    }
}

struct MetricStatusBadge: View {
    let status: MetricStatus
    let calibration: CalibrationStatus

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(status.displayLabel)
                .font(.headline)
                .foregroundStyle(color)
            switch status {
            case .validated:
                Text("La referencia cumplió los criterios de consistencia. Esto no demuestra la precisión: compárala con medidas reales.")
                    .font(.footnote)
            case .approximate:
                Text("Hay una escala calculable, pero no cumplió todos los criterios de validación.")
                    .font(.footnote)
            case .unscaled:
                Text(calibration == .invalid
                     ? "La referencia se declaró inválida: las medidas no tienen escala."
                     : "No hay escala métrica: las medidas están en unidades arbitrarias.")
                    .font(.footnote)
            }
        }
    }

    private var color: Color {
        switch status {
        case .validated: return .green
        case .approximate: return .orange
        case .unscaled: return .red
        }
    }
}

struct MeasurementRow: View {
    let measurement: Measurement
    /// Registra `M_real` (metros) y devuelve un mensaje de error o `nil`. Si es `nil`, no se ofrece registrarla.
    var onRegister: ((String, Double) async -> String?)?

    @State private var editing = false
    @State private var text = ""
    @State private var saving = false
    @State private var message: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(measurement.label)
            Text(valueText).font(.callout.monospaced())
            Text("\(measurement.metricStatus.displayLabel) · confianza \(measurement.confidence)")
                .font(.caption)
                .foregroundStyle(.secondary)
            if let absolute = measurement.absoluteErrorM, let relative = measurement.relativeErrorPercent,
               let real = measurement.mReal {
                Text(String(format: "M_real %.3f m · error %.3f m (%.2f %%)", real, absolute, relative))
                    .font(.caption)
            } else if measurement.mReal != nil {
                Text("M_real registrada; el error no se puede calcular sin escala métrica.")
                    .font(.caption)
                    .foregroundStyle(.orange)
            }
            ForEach(measurement.warnings, id: \.code) {
                Text("• \($0.message)").font(.caption2).foregroundStyle(.orange)
            }
            if onRegister != nil { registrationEditor }
        }
    }

    /// `M_real` es la referencia de validación (medida con cinta o láser), distinta del valor que
    /// produce ScanIt. Se registra en metros; el error lo calcula el backend.
    @ViewBuilder
    private var registrationEditor: some View {
        if editing {
            HStack {
                TextField("Medida real (m)", text: $text)
                    .keyboardType(.decimalPad)
                    .textFieldStyle(.roundedBorder)
                Button("Guardar") { Task { await save() } }
                    .disabled(saving)
                Button("Cancelar") { editing = false; message = nil }
                    .disabled(saving)
            }
        } else {
            Button(measurement.mReal == nil ? "Registrar M_real" : "Cambiar M_real") {
                text = measurement.mReal.map { String(format: "%.3f", $0) } ?? ""
                editing = true
            }
            .font(.caption)
        }
        if let message { Text(message).font(.caption2).foregroundStyle(.red) }
    }

    private func save() async {
        guard let meters = MRealInput.parseMeters(text) else {
            message = "Introduce la medida en metros (un número mayor que 0, p. ej. 3,20)."
            return
        }
        saving = true
        message = await onRegister?(measurement.measurementId, meters)
        saving = false
        if message == nil { editing = false }
    }

    private var valueText: String {
        if let meters = measurement.valueM {
            let approx = measurement.metricStatus == .approximate ? " (aprox.)" : ""
            return String(format: "%.3f m", meters) + approx
        }
        return String(format: "%.3f u.a. (sin escala)", measurement.value)
    }
}
