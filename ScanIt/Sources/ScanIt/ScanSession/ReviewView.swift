import SwiftUI

/// Revisión local de los frames aceptados antes de subirlos (fase `review`).
/// No hay captura manual: solo se confirma o se descarta el recorrido entero.
struct ReviewView: View {
    let frames: [CandidateFrame]
    let decision: ReferenceDecision?
    let onConfirm: (ModelMode, Bool) -> Void
    let onDiscard: () -> Void

    @State private var mode: ModelMode = .default
    @State private var alignWalls = false

    /// Miniaturas mostradas (repartidas por timestamp).
    private let thumbnailCount = 12

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Text("Revisión").font(.title2)
                Text("Frames aceptados: \(frames.count) · \(Self.sizeText(frames))")
                ForEach(zoneSummary, id: \.zone) { entry in
                    Text("\(CaptureZone.displayName(entry.zone)): \(entry.count)").font(.footnote.monospaced())
                }
                Text("Los sectores indican hacia dónde apuntaba el iPhone (porciones de 360°), no paredes.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                referenceNotice
                modePicker
                thumbnails
                Button("Subir y procesar") { onConfirm(mode, alignWalls) }
                    .buttonStyle(.borderedProminent)
                    .disabled(frames.isEmpty)
                Button("Descartar y repetir el recorrido", role: .destructive, action: onDiscard)
                    .buttonStyle(.bordered)
            }
            .padding()
        }
    }

    /// Qué modelo 3D se genera: la estructura es la vista por defecto y la más rápida.
    private var modePicker: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Modelo 3D").font(.headline)
            Picker("Modelo 3D", selection: $mode) {
                ForEach(ModelMode.allCases) { option in
                    Text(option.displayName).tag(option)
                }
            }
            .pickerStyle(.segmented)
            Text(mode.summary)
                .font(.footnote)
                .foregroundStyle(.secondary)
            Toggle("Alinear paredes (esquinas a 90°)", isOn: $alignWalls)
            Text("Endereza las paredes casi perpendiculares para que la habitación sea un rectángulo. Útil si tu habitación es rectangular; si no lo es, déjalo apagado. Una pared muy inclinada no se toca.")
                .font(.footnote)
                .foregroundStyle(.secondary)
        }
    }

    @ViewBuilder
    private var referenceNotice: some View {
        switch decision {
        case .useReference:
            Text("Antes de cerrar se comprobará que los marcadores aparecen lo suficiente.")
                .font(.footnote)
        case .deferReference:
            Text("Sin referencia: las mediciones serán aproximadas o sin escala.")
                .font(.footnote)
                .foregroundStyle(.orange)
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
        return ScrollView(.horizontal) {
            HStack {
                ForEach(sample, id: \.metadata.frameID) { frame in
                    AsyncImage(url: frame.imageURL) { image in
                        image.resizable().scaledToFill()
                    } placeholder: {
                        Color.gray.opacity(0.2)
                    }
                    .frame(width: 96, height: 72)
                    .clipped()
                }
            }
        }
    }
}
