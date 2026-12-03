#if os(iOS)
import SwiftUI

struct ScanDeletionAction: Identifiable {
    enum Purpose { case configurePIN, delete }
    let scan: SavedScan
    let purpose: Purpose
    var id: UUID { scan.id }
}

struct ScanDeletionSheet: View {
    let action: ScanDeletionAction
    let library: ScanLibrary

    @Environment(\.dismiss) private var dismiss
    @State private var pin = ""
    @State private var repeatedPIN = ""
    @State private var needsPIN: Bool?
    @State private var working = false
    @State private var removed = false
    @State private var errorMessage: String?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                ScreenTitle(title: action.purpose == .delete ? "Borrar de Cloudflare" : "PIN de borrado",
                            subtitle: action.scan.title)
                if action.purpose == .configurePIN {
                    Text("Guarda un PIN de seis dígitos para pedirlo al borrar este modelo.")
                    pinField("PIN de seis dígitos", text: $pin)
                    pinField("Repite el PIN", text: $repeatedPIN)
                    Button("Guardar PIN", action: configurePIN).buttonStyle(.scanItPrimary)
                } else {
                    Text(removed ? "El servidor confirmó el borrado del modelo y sus mediciones en Cloudflare." :
                         "Se borrarán el modelo 3D y sus mediciones de Cloudflare. Las fotos seguirán en el computador.")
                    if needsPIN == true && !removed { pinField("PIN de borrado", text: $pin) }
                    if !removed {
                        Button(working ? "Borrando…" : "Borrar de Cloudflare", role: .destructive) {
                            Task { await deleteFromCloud() }
                        }
                        .buttonStyle(.scanItDestructive)
                        .disabled(working || needsPIN == nil)
                    }
                }
                if let errorMessage {
                    Text(errorMessage).font(Theme.serif(.footnote)).foregroundStyle(Theme.danger)
                }
                Button(removed ? "Cerrar" : "Cancelar") { dismiss() }
                    .buttonStyle(.scanItSecondary)
                    .disabled(working)
            }
            .padding(24)
        }
        .scanItScreen()
        .preferredColorScheme(.light)
        .presentationDetents([.medium, .large])
        .interactiveDismissDisabled(working)
        .task {
            guard action.purpose == .delete else { return }
            do { needsPIN = try ScanDeletionSecurity.hasPIN(action.scan) }
            catch { errorMessage = "No se pudo comprobar la protección de borrado de este escaneo." }
        }
    }

    private func pinField(_ title: String, text: Binding<String>) -> some View {
        SecureField(title, text: text)
            .keyboardType(.numberPad)
            .textFieldStyle(.roundedBorder)
    }

    private func configurePIN() {
        guard pin == repeatedPIN else {
            errorMessage = "Los PIN no coinciden."
            return
        }
        do {
            try ScanDeletionSecurity.setPIN(pin, for: action.scan)
            dismiss()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    private func deleteFromCloud() async {
        guard !working, !removed else { return }
        working = true
        errorMessage = nil
        defer { working = false }
        let scan = action.scan
        let status: PublicationStatus
        do {
            let proof = try ScanDeletionSecurity.proof(for: scan, pin: pin)
            let client = try ScanItAPIClient(baseURLString: scan.serverURL.absoluteString)
            status = try await client.deletePublication(scanID: scan.scanID, proof: proof)
        } catch ScanItAPIError.server(_, let body) {
            if body?.errorCode == "R2_DELETE_FAILED" {
                do {
                    try library.updateStatus(id: scan.id, jobID: scan.jobID, processing: .completed, publication: .failed)
                } catch {
                    errorMessage = "El borrado quedó incompleto. El estado del historial local no se pudo actualizar."
                    return
                }
            }
            errorMessage = body?.message ?? "El servidor no pudo confirmar el borrado."
            return
        } catch ScanItAPIError.transport {
            errorMessage = "No se pudo confirmar el borrado. Comprueba la conexión y vuelve a intentarlo."
            return
        } catch {
            errorMessage = error.localizedDescription
            return
        }
        removed = true
        pin = ""
        do {
            try library.updateStatus(id: scan.id, jobID: scan.jobID, processing: .completed, publication: status)
        } catch {
            errorMessage = "Cloudflare confirmó el borrado. El estado del historial local no se pudo actualizar."
        }
    }
}
#endif
