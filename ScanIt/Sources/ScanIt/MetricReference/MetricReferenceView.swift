import SwiftUI

/// Pantalla de preparación de la referencia (fase `metricReference`).
/// Estilo del diseño «Configurar Escaneo».
struct MetricReferenceView: View {
    let reference: MetricReference
    let onContinue: () -> Void

    @State private var sideText = ""
    @State private var separationText = ""
    @State private var errorMessage: String?
    @State private var paper: SheetPaper = .letter
    @State private var downloadingSheet = false
    @State private var sheetURL: URL?
    @State private var sheetError: String?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                ScanItHeader(subtitle: "Escanear")
                Eyebrow(text: "Calibración espacial")
                ScreenTitle(title: "Referencia métrica",
                            subtitle: "Configura los marcadores antes de iniciar la captura.")
                instructions
                    .scanItCard()
                printableSheet
                    .scanItCard()
                VStack(alignment: .leading, spacing: 10) {
                    Text("Medidas reales (con regla), en centímetros").font(Theme.serif(.headline, weight: .bold))
                    fieldLabel("Lado del marcador impreso (cm)")
                    TextField("Lado del marcador impreso (cm)", text: $sideText)
                        .keyboardType(.decimalPad)
                        .scanItField()
                    fieldLabel("Distancia entre centros de los marcadores (cm)")
                    TextField("Distancia entre centros de los marcadores (cm)", text: $separationText)
                        .keyboardType(.decimalPad)
                        .scanItField()
                    if let errorMessage {
                        Text(errorMessage).font(Theme.serif(.footnote)).foregroundStyle(Theme.danger)
                    }
                }
                Button(action: useReference) {
                    Label("Usar referencia", systemImage: "viewfinder")
                }
                .buttonStyle(.scanItPrimary)
                Button("Hacerlo después") {
                    errorMessage = nil
                    reference.deferReference()
                    onContinue()
                }
                .buttonStyle(.scanItSecondary)
                Text("Si lo haces después, colocar la board al terminar el escaneo no escala el modelo retroactivamente: las mediciones se mostrarán como aproximadas o sin escala.")
                    .font(Theme.serif(.footnote))
                    .foregroundStyle(Theme.muted)
            }
            .padding()
        }
        .onAppear {
            if sideText.isEmpty { sideText = Self.format(reference.configuration.defaultMarkerSideM) }
            if separationText.isEmpty { separationText = Self.format(reference.configuration.defaultSeparationM) }
        }
    }

    private func fieldLabel(_ text: String) -> some View {
        Text(text.uppercased())
            .font(Theme.serif(.caption2, weight: .bold))
            .tracking(0.8)
            .foregroundStyle(Theme.muted)
    }

    private var instructions: some View {
        let board = reference.board
        return VStack(alignment: .leading, spacing: 8) {
            Text("Para mejores resultados").font(Theme.serif(.headline, weight: .bold))
            Group {
                Text("1. Imprime los dos marcadores ArUco (\(board.dictionary), IDs \(board.markerIDs.map(String.init).joined(separator: " y "))) al 100 %, sin ajustar a la página.")
                Text("2. Mide con una regla el lado real de un marcador impreso.")
                Text("3. Pégalos en superficies planas, visibles y separados entre sí; mide la distancia entre sus centros.")
                Text("4. No los muevas durante el escaneo: deben aparecer en el mismo recorrido.")
                Text("5. Al empezar el escaneo, la app te pedirá primero grabar los marcadores y después la habitación.")
            }
            .font(Theme.serif(.subheadline))
            .foregroundStyle(Theme.muted)
        }
    }

    /// Hoja imprimible (PDF del backend, generado con OpenCV). Se abre el menú
    /// Compartir: imprimir con AirPrint, guardar en Archivos o enviarla al PC.
    private var printableSheet: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Hoja imprimible").font(Theme.serif(.headline, weight: .bold))
            Text("Un marcador por página, con el lado indicado abajo, una regla de control de 10 cm y marcas de centro.")
                .font(Theme.serif(.footnote))
                .foregroundStyle(Theme.muted)
            Picker("Papel", selection: $paper) {
                ForEach(SheetPaper.allCases) { Text($0.displayName).tag($0) }
            }
            .pickerStyle(.segmented)
            .onChange(of: paper) { _, _ in sheetURL = nil }
            Button {
                Task { await downloadSheet() }
            } label: {
                if downloadingSheet {
                    ProgressView()
                } else {
                    Text("Descargar hoja (PDF) de \(sideText.isEmpty ? "?" : sideText) cm")
                }
            }
            .buttonStyle(.scanItSecondary)
            .disabled(downloadingSheet)
            if let sheetURL {
                ShareLink(item: sheetURL) {
                    Label("Imprimir o guardar la hoja", systemImage: "printer")
                }
                Text("Imprime al 100 % («Tamaño real»). Después mide el lado real con regla y corrígelo abajo si no coincide.")
                    .font(Theme.serif(.footnote))
                    .foregroundStyle(Theme.muted)
            }
            if let sheetError {
                Text(sheetError).font(Theme.serif(.footnote)).foregroundStyle(Theme.danger)
            }
        }
    }

    private func downloadSheet() async {
        sheetError = nil
        sheetURL = nil
        guard let side = Self.parseCentimeters(sideText) else {
            sheetError = "Indica el lado del marcador en centímetros (campo de abajo)."
            return
        }
        downloadingSheet = true
        defer { downloadingSheet = false }
        do {
            sheetURL = try await ScanItAPIClient().downloadCalibrationSheet(markerSideM: side, paper: paper)
        } catch {
            sheetError = "No se pudo descargar la hoja. " + ScanProcessingFlow.failure(for: error).message
        }
    }

    private func useReference() {
        guard let side = Self.parseCentimeters(sideText),
              let separation = Self.parseCentimeters(separationText) else {
            errorMessage = "Introduce las dos medidas como números en centímetros."
            return
        }
        do {
            try reference.useReference(markerSideM: side, markerSeparationM: separation)
            errorMessage = nil
            onContinue()
        } catch MetricReferenceError.markerSideOutOfRange(let min, let max) {
            errorMessage = "El lado debe estar entre \(Self.format(min)) y \(Self.format(max)) cm."
        } catch MetricReferenceError.separationOutOfRange(let min, let max) {
            errorMessage = "La distancia debe estar entre \(Self.format(min)) y \(Self.format(max)) cm."
        } catch {
            errorMessage = "Medidas no válidas."
        }
    }

    /// Texto en cm → metros; acepta coma decimal.
    private static func parseCentimeters(_ text: String) -> Double? {
        guard let cm = Double(text.replacingOccurrences(of: ",", with: ".")) else { return nil }
        return cm / 100
    }

    /// Metros → texto en cm.
    private static func format(_ meters: Double) -> String {
        String(format: "%g", meters * 100)
    }
}

/// Aviso fijo durante el recorrido (iOS no detecta ArUco; la confirmación
/// llega con la comprobación previa de la 006b).
struct ReferenceCaptureNotice: View {
    let decision: ReferenceDecision?

    var body: some View {
        switch decision {
        case .useReference:
            Text("Mantén visibles los marcadores en varios momentos del recorrido, desde ángulos distintos. Se comprobará antes de cerrar el escaneo.")
                .font(Theme.serif(.footnote))
                .foregroundStyle(Theme.muted)
        case .deferReference:
            Text("Sin referencia: las mediciones serán aproximadas o sin escala.")
                .font(Theme.serif(.footnote))
                .foregroundStyle(Theme.warn)
        case nil:
            EmptyView()
        }
    }
}

/// Paso 1 de la captura con referencia: grabar los marcadores antes de la
/// habitación, en la misma `ARSession`. El contador solo mide frames nítidos y
/// variados; si los marcadores se vieron bien lo decide el backend (006b).
struct ReferenceStageHeader: View {
    let snapshot: GuidanceSnapshot

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Paso 1 de 2 · Captura de los marcadores").font(Theme.serif(.headline, weight: .bold))
            Text("• Acércate a 0,5–1,5 m del marcador 0 y muévete en arco (izquierda, centro, derecha), sin girar solo el teléfono.")
            Text("• Repite con el marcador 1.")
            Text("• Que se vea también la pared alrededor del marcador y todo el cuadrado negro, sin reflejos.")
            Text("Frames de marcadores: \(snapshot.referenceCount) de \(snapshot.minReferenceFrames) mínimo (máx. \(snapshot.maxReferenceFrames))")
                .font(.footnote.monospaced())
                .foregroundStyle(snapshot.canContinueToRoom ? Theme.primary : Theme.ink)
        }
        .font(Theme.serif(.footnote))
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(10)
        .background(Theme.chip, in: RoundedRectangle(cornerRadius: 10))
    }
}

/// Paso 2 de la captura con referencia: recorrido de la habitación.
struct RoomStageHeader: View {
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Paso 2 de 2 · Recorrido de la habitación").font(Theme.serif(.headline, weight: .bold))
            Text("Recorre las paredes, el suelo y el techo. Si los marcadores vuelven a aparecer, mejor: no los muevas.")
        }
        .font(Theme.serif(.footnote))
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(10)
        .background(Theme.tile, in: RoundedRectangle(cornerRadius: 10))
    }
}

/// Resultado de la comprobación previa: dice si la referencia apareció lo
/// bastante o qué hay que repetir. Los motivos vienen del backend.
struct ReferenceCheckResultView: View {
    let result: ReferenceCheckResponse

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if result.sufficient {
                Text("Referencia suficiente: puedes cerrar el escaneo.").font(Theme.serif(.headline, weight: .bold))
            } else {
                Text("Referencia insuficiente: repite el recorrido mostrando los dos marcadores.")
                    .font(Theme.serif(.headline, weight: .bold))
                    .foregroundStyle(Theme.warn)
            }
            Text("Frames comprobados: \(result.framesChecked) · con marcadores: \(result.framesWithDetections)")
                .font(Theme.serif(.footnote))
            ForEach(result.markers, id: \.markerId) { marker in
                Text("Marcador \(marker.markerId): \(marker.frameCount) frames")
                    .font(Theme.serif(.footnote))
            }
            ForEach(result.reasons, id: \.self.code) { reason in
                Text("• \(reason.message)").font(Theme.serif(.footnote)).foregroundStyle(Theme.muted)
            }
        }
    }
}
