import SwiftUI

/// Subida (fase `upload`): comprobación previa de la referencia y envío por
/// lotes. Un fallo de red permite reanudar sin duplicar frames.
struct UploadView: View {
    let flow: ScanProcessingFlow
    let onRepeatCapture: () -> Void

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                ScanItHeader(subtitle: "Escanear")
                switch flow.step {
                case .referenceReview(let result):
                    Eyebrow(text: "Comprobación de la referencia")
                    ScreenTitle(title: "Revisa la referencia")
                    ReferenceCheckResultView(result: result)
                        .scanItCard()
                    Text("Los marcadores no aparecieron lo suficiente. Lo recomendable es repetir el recorrido; si continúas, el modelo se generará sin escala validada.")
                        .font(Theme.serif(.footnote))
                        .foregroundStyle(Theme.warn)
                    Button("Repetir el recorrido", action: onRepeatCapture)
                        .buttonStyle(.scanItPrimary)
                    Button("Continuar sin escala validada") { flow.continueWithoutValidatedReference() }
                        .buttonStyle(.scanItSecondary)
                case .failed(let failure):
                    FlowFailureView(failure: failure, onRetry: { flow.retry() }, onRepeatCapture: onRepeatCapture)
                default:
                    Eyebrow(text: "Subida")
                    ScreenTitle(title: "Subiendo tu escaneo...", subtitle: stepText)
                    VStack(alignment: .leading, spacing: 12) {
                        ProgressView(value: Double(flow.uploadedCount), total: Double(max(flow.totalCount, 1)))
                            .tint(Theme.primary)
                        Text("Frames subidos: \(flow.uploadedCount) de \(flow.totalCount)")
                            .font(.footnote.monospaced())
                            .foregroundStyle(Theme.muted)
                        if let result = flow.checkResult, result.sufficient {
                            Text("Referencia suficiente: \(result.framesWithDetections) frames con marcadores.")
                                .font(Theme.serif(.footnote))
                        }
                    }
                    .scanItCard()
                }
            }
            .padding()
        }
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

/// Procesamiento en el backend (fase `processing`), con el aspecto de «Reconstrucción 3D».
/// Distingue la subida (ya terminada) del trabajo del backend y de la publicación. No inventa
/// porcentajes ni tiempos: solo muestra la etapa real que informa el backend.
struct ProcessingView: View {
    let flow: ScanProcessingFlow
    let onRepeatCapture: () -> Void
    let onContinueCapture: () -> Void
    let onAbandonCapture: () -> Void

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                ScanItHeader(subtitle: "Escanear")
                if let warning = flow.libraryWarning {
                    Text(warning).font(Theme.serif(.footnote)).foregroundStyle(Theme.warn)
                        .textSelection(.enabled)
                }
                if case .failed(let failure) = flow.step {
                    if failure.canContinueCapture {
                        ScreenTitle(title: "Sigue escaneando", subtitle: failure.message)
                        Text("Añade tomas que se solapen con las anteriores. Se conservarán las imágenes que ya capturaste.")
                            .font(Theme.serif(.body))
                        Button("Seguir escaneando", action: onContinueCapture)
                            .buttonStyle(.scanItPrimary)
                        Button("Dejar de intentarlo", action: onAbandonCapture)
                            .buttonStyle(.scanItSecondary)
                    } else {
                        FlowFailureView(failure: failure, onRetry: { flow.retry() }, onRepeatCapture: onRepeatCapture)
                    }
                    if let log = flow.job?.log, !log.isEmpty {
                        ScrollView { Text(String(log.suffix(1500))).font(.caption2.monospaced()) }
                            .frame(maxHeight: 160)
                            .scanItCard(padding: 10)
                    }
                } else {
                    Eyebrow(text: "Reconstrucción en el backend")
                    ScreenTitle(title: "Construyendo tu espacio...",
                                subtitle: "Subida completada. El backend reconstruye el modelo; puede tardar varios minutos.")
                    VStack(alignment: .leading, spacing: 14) {
                        Text("FASES DEL PROCESAMIENTO")
                            .font(Theme.serif(.caption2, weight: .bold))
                            .tracking(0.8)
                            .foregroundStyle(Theme.muted)
                        PhaseRow(state: .done, title: "Imágenes subidas",
                                 detail: "\(flow.uploadedCount) de \(flow.totalCount) fotogramas enviados.")
                        PhaseRow(state: .active, title: "Reconstruyendo el modelo",
                                 detail: flow.job.map { $0.processingStatus.displayLabel } ?? "Esperando al backend…")
                        PhaseRow(state: .pending, title: "Publicando el resultado",
                                 detail: "Generación del modelo 3D y publicación en el almacenamiento.")
                    }
                    .scanItCard()
                    if let stage = flow.job?.stage {
                        Text("Etapa: \(stage)")
                            .font(.footnote.monospaced())
                            .foregroundStyle(Theme.muted)
                    }
                }
            }
            .padding()
        }
    }
}

/// Error explícito con las acciones que correspondan.
struct FlowFailureView: View {
    let failure: FlowFailure
    let onRetry: () -> Void
    let onRepeatCapture: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            StatusChip(text: "Error", tone: .danger)
            Text(failure.message)
                .font(Theme.serif(.body))
            if failure.retryable {
                Button("Reintentar (reanuda la subida)", action: onRetry)
                    .buttonStyle(.scanItPrimary)
            }
            Button("Empezar de nuevo", action: onRepeatCapture)
                .buttonStyle(.scanItSecondary)
        }
        .scanItCard()
    }
}

/// Resultado (fase `result`): estado métrico, publicación y mediciones con su
/// etiqueta. Una escala no validada nunca se presenta como validada.
/// Estilo de «Detalle del espacio» / «Mediciones y cotas».
struct ResultView: View {
    let flow: ScanProcessingFlow
    let onFinish: () -> Void

    #if os(iOS)
    @State private var viewerConfiguration: ViewerConfiguration?
    @State private var viewerError: String?
    @State private var editingScan: SavedScan?
    @State private var deletionAction: ScanDeletionAction?
    #endif

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                ScanItHeader(subtitle: "Detalle del espacio")
                #if os(iOS)
                if let entry = flow.library.scan(flow.savedScanID) {
                    Button { editingScan = entry } label: {
                        Label(entry.name ?? "Poner nombre al escaneo", systemImage: "pencil")
                    }
                    .buttonStyle(.scanItSecondary)
                    if ScanDeletionSecurity.owns(entry), (try? ScanDeletionSecurity.hasPIN(entry)) == false {
                        Button {
                            deletionAction = ScanDeletionAction(scan: entry, purpose: .configurePIN)
                        } label: {
                            Label("Asignar PIN de borrado", systemImage: "lock")
                        }
                        .buttonStyle(.scanItSecondary)
                    }
                }
                #endif
                if let warning = flow.libraryWarning {
                    Text(warning).font(Theme.serif(.footnote)).foregroundStyle(Theme.warn)
                        .textSelection(.enabled)
                }
                if let response = flow.measurements {
                    ScreenTitle(title: "Tu espacio está listo.",
                                subtitle: "El modelo tridimensional se ha generado. Revisa el estado de la escala antes de fiarte de las medidas.")
                    MetricStatusBadge(status: response.metricStatus, calibration: response.calibrationStatus)
                    if let check = flow.checkResult, !check.sufficient {
                        Text("Continuaste tras una comprobación previa insuficiente: la escala no se considera validada.")
                            .font(Theme.serif(.footnote))
                            .foregroundStyle(Theme.warn)
                    }
                    if let models = flow.models {
                        publicationRow(models.publicationStatus)
                    }
                    modelSection
                    measurementsSection(response)
                } else {
                    ScreenTitle(title: "Resultado")
                    Text("Sin resultado disponible.").foregroundStyle(Theme.muted)
                    modelSection
                }
                Button("Nuevo escaneo", action: onFinish)
                    .buttonStyle(.scanItSecondary)
            }
            .padding()
        }
        #if os(iOS)
        .sheet(item: $editingScan) { scan in
            ScanNameEditor(scan: scan, library: flow.library)
        }
        .sheet(item: $deletionAction) { action in
            ScanDeletionSheet(action: action, library: flow.library)
        }
        .fullScreenCover(item: $viewerConfiguration) { configuration in
            ViewerScreen(configuration: configuration, onThumbnail: thumbnailHandler) {
                viewerConfiguration = nil
            }
        }
        #endif
    }

    private func publicationRow(_ status: PublicationStatus) -> some View {
        HStack {
            Text("Publicación").font(Theme.serif(.subheadline, weight: .semibold))
            Spacer()
            StatusChip(text: Self.publicationText(status), tone: status == .published ? .ok : (status == .failed ? .danger : .warn))
        }
        .scanItCard(padding: 12)
    }

    private func measurementsSection(_ response: MeasurementsResponse) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Mediciones").font(Theme.serif(.title3, weight: .bold))
            if response.measurements.isEmpty {
                Text("El backend no devolvió mediciones.").foregroundStyle(Theme.muted)
            }
            ForEach(response.measurements, id: \.measurementId) { measurement in
                MeasurementRow(measurement: measurement) { id, meters in
                    await flow.registerMReal(measurementID: id, meters: meters)
                }
                .scanItCard()
            }
        }
    }

    /// Visor 3D (Task 014): solo si el modelo está publicado en R2. La app no maneja URLs ni
    /// claves: el visor web pide URLs prefirmadas al backend.
    @ViewBuilder
    private var modelSection: some View {
        if flow.models?.publicationStatus == .published, flow.scanID != nil {
            #if os(iOS)
            Button(action: openViewer) {
                Label("Ver modelo 3D", systemImage: "cube.transparent")
            }
            .buttonStyle(.scanItPrimary)
            if let viewerError {
                Text(viewerError).font(Theme.serif(.footnote)).foregroundStyle(Theme.danger)
            }
            #endif
        } else {
            Text("El modelo 3D no se puede abrir: todavía no está publicado en el almacenamiento (R2).")
                .font(Theme.serif(.footnote))
                .foregroundStyle(Theme.muted)
        }
    }

    #if os(iOS)
    private var thumbnailHandler: ((Data) -> Void)? {
        guard let id = flow.savedScanID, !flow.library.hasModelThumbnail(for: id) else { return nil }
        return { data in
            do {
                try flow.library.storeThumbnail(data, for: id, kind: .model)
            } catch {
                viewerError = "No se pudo guardar la miniatura del modelo."
            }
        }
    }

    private func openViewer() {
        viewerError = nil
        guard let scanID = flow.scanID, let serverURL = flow.scanServerURL else { return }
        do {
            viewerConfiguration = try ViewerConfiguration(apiBaseURL: serverURL, scanID: scanID)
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
        VStack(alignment: .leading, spacing: 8) {
            StatusChip(text: status.displayLabel, tone: tone)
            switch status {
            case .validated:
                Text("La referencia cumplió los criterios de consistencia. Esto no demuestra la precisión: compárala con medidas reales.")
            case .approximate:
                Text("Hay una escala calculable, pero no cumplió todos los criterios de validación.")
            case .unscaled:
                Text(calibration == .invalid
                     ? "La referencia se declaró inválida: las medidas no tienen escala."
                     : "No hay escala métrica: las medidas están en unidades arbitrarias.")
            }
        }
        .font(Theme.serif(.footnote))
        .foregroundStyle(Theme.muted)
        .scanItCard()
    }

    private var tone: ChipTone {
        switch status {
        case .validated: return .ok
        case .approximate: return .warn
        case .unscaled: return .danger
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
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline) {
                Text(measurement.label).font(Theme.serif(.subheadline, weight: .semibold))
                Spacer()
                StatusChip(text: measurement.metricStatus.displayLabel, tone: tone)
            }
            Text(valueText).font(Theme.serif(.title2, weight: .bold))
            Text("confianza \(measurement.confidence)")
                .font(Theme.serif(.caption))
                .foregroundStyle(Theme.muted)
            if let absolute = measurement.absoluteErrorM, let relative = measurement.relativeErrorPercent,
               let real = measurement.mReal {
                Text(String(format: "M_real %.3f m · error %.3f m (%.2f %%)", real, absolute, relative))
                    .font(Theme.serif(.caption))
            } else if measurement.mReal != nil {
                Text("M_real registrada; el error no se puede calcular sin escala métrica.")
                    .font(Theme.serif(.caption))
                    .foregroundStyle(Theme.warn)
            }
            ForEach(measurement.warnings, id: \.code) {
                Text("• \($0.message)").font(Theme.serif(.caption2)).foregroundStyle(Theme.warn)
            }
            if onRegister != nil { registrationEditor }
        }
    }

    private var tone: ChipTone {
        switch measurement.metricStatus {
        case .validated: return .ok
        case .approximate: return .warn
        case .unscaled: return .danger
        }
    }

    /// `M_real` es la referencia de validación (medida con cinta o láser), distinta del valor que
    /// produce ScanIt. Se registra en metros; el error lo calcula el backend.
    @ViewBuilder
    private var registrationEditor: some View {
        if editing {
            VStack(alignment: .leading, spacing: 8) {
                TextField("Medida real (m)", text: $text)
                    .keyboardType(.decimalPad)
                    .scanItField()
                HStack {
                    Button("Guardar") { Task { await save() } }
                        .buttonStyle(.scanItPrimary)
                        .disabled(saving)
                    Button("Cancelar") { editing = false; message = nil }
                        .buttonStyle(.scanItSecondary)
                        .disabled(saving)
                }
            }
        } else {
            Button(measurement.mReal == nil ? "Registrar M_real" : "Cambiar M_real") {
                text = measurement.mReal.map { String(format: "%.3f", $0) } ?? ""
                editing = true
            }
            .font(Theme.serif(.caption, weight: .semibold))
        }
        if let message { Text(message).font(Theme.serif(.caption2)).foregroundStyle(Theme.danger) }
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
