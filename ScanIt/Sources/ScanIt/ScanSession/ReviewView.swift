import SwiftUI

/// Revisión local de los frames aceptados antes de subirlos (fase `review`).
/// No hay captura manual: solo se confirma o se descarta el recorrido entero.
/// Estilo del diseño «Resultado del escaneo» (ficha con tiles y acciones al final).
struct ReviewView: View {
    let frames: [CandidateFrame]
    let decision: ReferenceDecision?
    let previousAttemptFrameCount: Int?
    let onConfirm: (ModelMode, Bool) -> Void
    let onContinueCapture: (() -> Void)?
    let onDiscard: () -> Void

    @State private var mode: ModelMode
    @State private var alignWalls: Bool

    init(frames: [CandidateFrame], decision: ReferenceDecision?, previousAttemptFrameCount: Int? = nil,
         mode: ModelMode = .default, alignWalls: Bool = false,
         onConfirm: @escaping (ModelMode, Bool) -> Void, onContinueCapture: (() -> Void)? = nil,
         onDiscard: @escaping () -> Void) {
        self.frames = frames
        self.decision = decision
        self.previousAttemptFrameCount = previousAttemptFrameCount
        self.onConfirm = onConfirm
        self.onContinueCapture = onContinueCapture
        self.onDiscard = onDiscard
        _mode = State(initialValue: mode)
        _alignWalls = State(initialValue: alignWalls)
    }

    /// Miniaturas mostradas (repartidas por timestamp).
    private let thumbnailCount = 12

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                ScanItHeader(subtitle: "Escanear")
                StatusChip(text: "Recorrido terminado", tone: .ok)
                ScreenTitle(title: "Revisión",
                            subtitle: "Comprueba la captura antes de subirla y procesarla.")
                summaryCard
                thumbnails
                referenceNotice
                modePicker
                    .scanItCard()
                if let previousAttemptFrameCount, frames.count <= previousAttemptFrameCount {
                    Text("Vuelve a la cámara y añade al menos una toma para volver a comprobar la captura.")
                        .font(Theme.serif(.footnote))
                        .foregroundStyle(Theme.warn)
                }
                Button { onConfirm(mode, alignWalls) } label: {
                    Label("Comprobar y procesar", systemImage: "icloud.and.arrow.up")
                }
                .buttonStyle(.scanItPrimary)
                .disabled(frames.count <= (previousAttemptFrameCount ?? 0))
                if let onContinueCapture {
                    Button("Volver a la cámara", action: onContinueCapture)
                        .buttonStyle(.scanItSecondary)
                }
                Button(previousAttemptFrameCount == nil ? "Descartar y repetir el recorrido" : "Dejar de intentarlo",
                       role: .destructive, action: onDiscard)
                    .buttonStyle(.scanItDestructive)
            }
            .padding()
        }
    }

    /// Ficha técnica de la captura: total, tamaño y frames por zona.
    private var summaryCard: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Ficha de captura").font(Theme.serif(.title3, weight: .bold))
            HStack(spacing: 10) {
                StatTile(label: "Frames aceptados", value: "\(frames.count)")
                StatTile(label: "Tamaño", value: Self.sizeText(frames))
            }
            ForEach(zoneSummary, id: \.zone) { entry in
                HStack {
                    Text(CaptureZone.displayName(entry.zone))
                    Spacer()
                    Text("\(entry.count)").font(.footnote.monospaced())
                }
                .font(Theme.serif(.subheadline))
            }
            Text("Los sectores indican hacia dónde apuntaba el iPhone (porciones de 360°), no paredes.")
                .font(Theme.serif(.caption))
                .foregroundStyle(Theme.muted)
        }
        .scanItCard()
    }

    /// Qué modelo 3D se genera: la estructura es la vista por defecto y la más rápida.
    private var modePicker: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Modelo 3D").font(Theme.serif(.headline, weight: .bold))
            Picker("Modelo 3D", selection: $mode) {
                ForEach(ModelMode.allCases) { option in
                    Text(option.displayName).tag(option)
                }
            }
            .pickerStyle(.segmented)
            Text(mode.summary)
                .font(Theme.serif(.footnote))
                .foregroundStyle(Theme.muted)
            Toggle("Alinear paredes (esquinas a 90°)", isOn: $alignWalls)
                .font(Theme.serif(.subheadline, weight: .semibold))
            Text("Endereza las paredes casi perpendiculares para que la habitación sea un rectángulo. Útil si tu habitación es rectangular; si no lo es, déjalo apagado. Una pared muy inclinada no se toca.")
                .font(Theme.serif(.footnote))
                .foregroundStyle(Theme.muted)
        }
    }

    @ViewBuilder
    private var referenceNotice: some View {
        switch decision {
        case .useReference:
            Text("Antes de cerrar se comprobará que los marcadores aparecen lo suficiente.")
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

    /// Frames por zona, en orden alfabético.
    private var zoneSummary: [(zone: String, count: Int)] {
        Dictionary(grouping: frames, by: \.zone)
            .map { (zone: $0.key, count: $0.value.count) }
            .sorted { $0.zone < $1.zone }
    }

    private static func sizeText(_ frames: [CandidateFrame]) -> String {
        let bytes = frames.reduce(Int64(0)) { total, frame in
            let size = (try? frame.imageURL.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0
            return total + Int64(size)
        }
        return ByteCountFormatter.string(fromByteCount: bytes, countStyle: .file)
    }

    /// `AsyncImage` carga los JPEG fuera del hilo principal.
    private var thumbnails: some View {
        let sample = UploadPlanner.referenceCheckSubset(frames, count: thumbnailCount)
        return ScrollView(.horizontal, showsIndicators: false) {
            HStack {
                ForEach(sample, id: \.metadata.frameID) { frame in
                    AsyncImage(url: frame.imageURL) { image in
                        image.resizable().scaledToFill()
                    } placeholder: {
                        Theme.tile
                    }
                    .frame(width: 96, height: 72)
                    .clipShape(RoundedRectangle(cornerRadius: 10))
                }
            }
        }
    }
}
