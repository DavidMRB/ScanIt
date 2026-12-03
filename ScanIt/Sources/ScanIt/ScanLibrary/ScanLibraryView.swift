#if os(iOS)
import SwiftUI
import UIKit

struct ScanLibraryView: View {
    let library: ScanLibrary
    let onClose: () -> Void

    @Environment(\.scenePhase) private var scenePhase
    @State private var editingScan: SavedScan?
    @State private var deletionAction: ScanDeletionAction?
    @State private var openedViewer: ViewerConfiguration?
    @State private var error: String?
    @State private var refreshMessage: String?
    @State private var refreshing = false

    var body: some View {
        VStack(spacing: 0) {
            ScanItHeader(subtitle: "Mis escaneos", onBack: onClose)
                .padding(.horizontal)
                .padding(.vertical, 8)
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 16) {
                    ScreenTitle(title: "Mis escaneos")
                    if let message = library.loadError {
                        Text(message).foregroundStyle(Theme.danger)
                    } else if library.scans.isEmpty {
                        Text("Los escaneos que envíes desde este iPhone aparecerán aquí.")
                            .foregroundStyle(Theme.muted)
                            .scanItCard()
                    }
                    if let refreshMessage {
                        Text(refreshMessage).font(Theme.serif(.footnote)).foregroundStyle(Theme.muted)
                    }
                    ForEach(library.scans) { scan in
                        card(scan)
                    }
                }
                .padding()
            }
            .refreshable { await refresh() }
        }
        .scanItScreen()
        .preferredColorScheme(.light)
        .task(id: scenePhase) {
            if scenePhase == .active { await refresh() }
        }
        .sheet(item: $editingScan) { scan in
            ScanNameEditor(scan: scan, library: library)
        }
        .sheet(item: $deletionAction) { action in
            ScanDeletionSheet(action: action, library: library)
        }
        .fullScreenCover(item: $openedViewer) { configuration in
            ViewerScreen(configuration: configuration, onThumbnail: thumbnailHandler(for: configuration)) {
                openedViewer = nil
            }
        }
        .alert("Mis escaneos", isPresented: Binding(get: { error != nil }, set: { if !$0 { error = nil } })) {
            Button("Entendido", role: .cancel) {}
        } message: {
            Text(error ?? "")
        }
    }

    private func card(_ scan: SavedScan) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Group {
                if scan.canOpen {
                    Button {
                        do {
                            openedViewer = try ViewerConfiguration(apiBaseURL: scan.serverURL, scanID: scan.scanID)
                        } catch {
                            self.error = "No se pudo preparar el visor para este escaneo."
                        }
                    } label: { cover(scan) }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Abrir modelo de \(scan.title)")
                } else {
                    cover(scan)
                }
            }
            HStack(alignment: .top, spacing: 8) {
                VStack(alignment: .leading, spacing: 5) {
                    Text(scan.title).font(Theme.serif(.headline, weight: .semibold))
                    Text(scan.createdAt, format: .dateTime.day().month().year().hour().minute())
                        .font(Theme.serif(.footnote)).foregroundStyle(Theme.muted)
                }
                Spacer(minLength: 0)
                Menu {
                    Button("Cambiar nombre", systemImage: "pencil") { editingScan = scan }
                    Button("Copiar código", systemImage: "doc.on.doc") { UIPasteboard.general.string = scan.scanID }
                    if ScanDeletionSecurity.owns(scan) {
                        if (try? ScanDeletionSecurity.hasPIN(scan)) == false {
                            Button("Asignar PIN de borrado", systemImage: "lock") {
                                deletionAction = ScanDeletionAction(scan: scan, purpose: .configurePIN)
                            }
                        }
                        if scan.processingStatus == .completed && scan.publicationStatus != .notPublished {
                            Button("Borrar de Cloudflare", systemImage: "trash", role: .destructive) {
                                deletionAction = ScanDeletionAction(scan: scan, purpose: .delete)
                            }
                        }
                    }
                } label: {
                    Image(systemName: "ellipsis.circle")
                        .font(.title3)
                        .padding(8)
                }
                .accessibilityLabel("Opciones de \(scan.title)")
            }
            HStack {
                Text(scan.scanID).font(.caption.monospaced()).foregroundStyle(Theme.muted)
                    .textSelection(.enabled)
                Spacer(minLength: 0)
                status(for: scan)
            }
        }
        .scanItCard(padding: 12)
    }

    private func cover(_ scan: SavedScan) -> some View {
        GeometryReader { geometry in
            ZStack(alignment: .bottomTrailing) {
                if let url = library.thumbnailURL(for: scan.id), let thumbnail = UIImage(contentsOfFile: url.path) {
                    Image(uiImage: thumbnail)
                        .resizable()
                        .scaledToFill()
                        .frame(width: geometry.size.width, height: geometry.size.height)
                        .accessibilityHidden(true)
                } else {
                    Theme.tile.overlay {
                        Image(systemName: "cube.transparent").font(.largeTitle).foregroundStyle(Theme.primary)
                    }
                    .accessibilityHidden(true)
                }
                if scan.canOpen {
                    Label("Ver en 3D", systemImage: "cube")
                        .font(Theme.serif(.caption, weight: .semibold))
                        .padding(8)
                        .background(.regularMaterial, in: Capsule())
                        .padding(8)
                }
            }
        }
        .frame(height: 154)
        .clipShape(RoundedRectangle(cornerRadius: Theme.corner))
    }

    private func status(for scan: SavedScan) -> StatusChip {
        switch scan.processingStatus {
        case .completed:
            switch scan.publicationStatus {
            case .published: return StatusChip(text: "Listo", tone: .ok)
            case .failed: return StatusChip(text: "Publicación fallida", tone: .danger)
            case .notPublished: return StatusChip(text: "Sin publicar", tone: .warn)
            }
        case .failed: return StatusChip(text: "Fallido", tone: .danger)
        default: return StatusChip(text: "En proceso", tone: .info)
        }
    }

    private func thumbnailHandler(for configuration: ViewerConfiguration) -> ((Data) -> Void)? {
        guard let scan = library.scans.first(where: {
            $0.scanID == configuration.scanID && $0.serverURL == configuration.apiBaseURL
        }), !library.hasModelThumbnail(for: scan.id) else { return nil }
        return { data in
            do {
                try library.storeThumbnail(data, for: scan.id, kind: .model)
            } catch {
                self.error = "No se pudo guardar la miniatura del modelo."
            }
        }
    }

    private func refresh() async {
        guard !refreshing else { return }
        refreshing = true
        defer { refreshing = false }
        var couldNotRefresh = false
        for scan in library.scans where !scan.canOpen {
            do {
                let client = try ScanItAPIClient(baseURLString: scan.serverURL.absoluteString)
                let response = try await client.getScan(scanID: scan.scanID)
                try Task.checkCancellation()
                guard let remote = response.latestJob, library.scan(scan.id)?.jobID == scan.jobID else { continue }
                let id = try library.recordJob(scanID: scan.scanID, serverURL: scan.serverURL,
                                               jobID: remote.jobId, status: remote.processingStatus)
                try library.updateStatus(id: id, jobID: remote.jobId, processing: remote.processingStatus,
                                         publication: response.publicationStatus)
            } catch {
                if Task.isCancelled { return }
                couldNotRefresh = true
            }
        }
        refreshMessage = couldNotRefresh ? "Algunos estados no se pudieron actualizar. Desliza hacia abajo para reintentar." : nil
    }
}

struct ScanNameEditor: View {
    let scan: SavedScan
    let library: ScanLibrary
    @Environment(\.dismiss) private var dismiss
    @State private var name: String
    @State private var error: String?

    init(scan: SavedScan, library: ScanLibrary) {
        self.scan = scan
        self.library = library
        _name = State(initialValue: scan.name ?? "")
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            ScreenTitle(title: "Nombre del escaneo")
            TextField(scan.title, text: $name)
                .textFieldStyle(.roundedBorder)
                .accessibilityLabel("Nombre del escaneo")
                .onSubmit(save)
            if let error {
                Text(error).foregroundStyle(Theme.danger)
            }
            Button("Guardar", action: save).buttonStyle(.scanItPrimary)
            Button("Cancelar") { dismiss() }.buttonStyle(.scanItSecondary)
            Spacer(minLength: 0)
        }
        .padding(24)
        .scanItScreen()
        .presentationDetents([.medium, .large])
        .preferredColorScheme(.light)
    }

    private func save() {
        do {
            try library.rename(scan.id, to: name)
            dismiss()
        } catch {
            self.error = error.localizedDescription
        }
    }
}
#endif
