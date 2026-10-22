import SwiftUI

/// Pantalla de preparación de la referencia (fase `metricReference`).
struct MetricReferenceView: View {
    let reference: MetricReference
    let onContinue: () -> Void

    @State private var sideText = ""
    @State private var separationText = ""
    @State private var errorMessage: String?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Text("Referencia métrica").font(.title2)
                instructions
                Divider()
                Text("Medidas reales (con regla), en centímetros").font(.headline)
                TextField("Lado del marcador impreso (cm)", text: $sideText)
                    .keyboardType(.decimalPad)
                    .textFieldStyle(.roundedBorder)
                TextField("Distancia entre centros de los marcadores (cm)", text: $separationText)
                    .keyboardType(.decimalPad)
                    .textFieldStyle(.roundedBorder)
                if let errorMessage {
                    Text(errorMessage).foregroundStyle(.red)
                }
                Button("Usar referencia", action: useReference)
                    .buttonStyle(.borderedProminent)
                Button("Hacerlo después") {
                    errorMessage = nil
                    reference.deferReference()
                    onContinue()
                }
                .buttonStyle(.bordered)
                Text("Si lo haces después, colocar la board al terminar el escaneo no escala el modelo retroactivamente: las mediciones se mostrarán como aproximadas o sin escala.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
            .padding()
        }
        .onAppear {
            if sideText.isEmpty { sideText = Self.format(reference.configuration.defaultMarkerSideM) }
            if separationText.isEmpty { separationText = Self.format(reference.configuration.defaultSeparationM) }
        }
    }

    private var instructions: some View {
        let board = reference.board
        return VStack(alignment: .leading, spacing: 6) {
            Text("1. Imprime los dos marcadores ArUco (\(board.dictionary), IDs \(board.markerIDs.map(String.init).joined(separator: " y "))) al 100 %, sin ajustar a la página.")
            Text("2. Mide con una regla el lado real de un marcador impreso.")
            Text("3. Pégalos en superficies planas, visibles y separados entre sí; mide la distancia entre sus centros.")
            Text("4. No los muevas durante el escaneo: deben aparecer en el mismo recorrido.")
            Text("Hoja imprimible: pendiente (se generará con OpenCV en el backend).")
                .font(.footnote)
                .foregroundStyle(.secondary)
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
                .font(.footnote)
        case .deferReference:
            Text("Sin referencia: las mediciones serán aproximadas o sin escala.")
                .font(.footnote)
                .foregroundStyle(.orange)
        case nil:
            EmptyView()
        }
    }
}

/// Resultado de la comprobación previa: dice si la referencia apareció lo
/// bastante o qué hay que repetir. Los motivos vienen del backend.
struct ReferenceCheckResultView: View {
    let result: ReferenceCheckResponse

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if result.sufficient {
                Text("Referencia suficiente: puedes cerrar el escaneo.").font(.headline)
            } else {
                Text("Referencia insuficiente: repite el recorrido mostrando los dos marcadores.")
                    .font(.headline)
                    .foregroundStyle(.orange)
            }
            Text("Frames comprobados: \(result.framesChecked) · con marcadores: \(result.framesWithDetections)")
                .font(.footnote)
            ForEach(result.markers, id: \.markerId) { marker in
                Text("Marcador \(marker.markerId): \(marker.frameCount) frames")
                    .font(.footnote)
            }
            ForEach(result.reasons, id: \.self.code) { reason in
                Text("• \(reason.message)").font(.footnote).foregroundStyle(.secondary)
            }
        }
    }
}
