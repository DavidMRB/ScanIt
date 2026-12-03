#if os(iOS)
import CryptoKit
import LocalAuthentication
import SwiftUI
import UIKit
import VisionKit

@MainActor
enum OwnerEditing {
    static func confirm(_ scanID: String) async throws {
        let context = LAContext()
        guard try await context.evaluatePolicy(.deviceOwnerAuthentication,
                                               localizedReason: "Autorizar cambios en el escaneo \(scanID).") else {
            throw NSError(domain: "ScanIt", code: 3, userInfo: [NSLocalizedDescriptionKey: "No se confirmó la edición."])
        }
    }

    static func approve(_ payload: String, apiBaseURL: URL, expectedScanID: String? = nil) async throws {
        let parts = payload.split(separator: ":", omittingEmptySubsequences: false)
        guard parts.count == 3, parts[0] == "scanit-edit-v1",
              ViewerConfiguration.isValidScanID(String(parts[1])),
              (expectedScanID.map { String(parts[1]) == $0 } ?? true),
              parts[2].utf8.count == 32, parts[2].utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) })
        else { throw NSError(domain: "ScanIt", code: 1, userInfo: [NSLocalizedDescriptionKey: "El QR de edición no es válido o no corresponde al escaneo abierto."]) }
        let scanID = String(parts[1])
        let session = parts[2]
        try await confirm(scanID)
        let signature = try ScanDeletionSecurity.signEditAuthorization(
            Data("scanit-edit-v1\n\(scanID)\n\(session)".utf8))
        let path = "scans/\(scanID)/edit-sessions/\(session)/approve"
        var request = URLRequest(url: apiBaseURL.appendingPathComponent(path))
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONSerialization.data(withJSONObject: ["signature": signature])
        let (data, response) = try await URLSession.shared.data(for: request)
        guard (response as? HTTPURLResponse)?.statusCode == 204 else {
            let body = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
            throw NSError(domain: "ScanIt", code: 2, userInfo: [
                NSLocalizedDescriptionKey: body?["message"] as? String ?? "No se pudo autorizar la edición."
            ])
        }
    }

    static func saveFinish(_ payload: String, configuration: ViewerConfiguration) async throws -> [String: Any] {
        try await confirm(configuration.scanID)
        let body = Data(payload.utf8)
        let path = "scans/\(configuration.scanID)/finishes"
        let url = configuration.apiBaseURL.appendingPathComponent(path)
        let nonce = UUID().uuidString.lowercased().replacingOccurrences(of: "-", with: "")
        let issued = Int(Date().timeIntervalSince1970)
        let digest = SHA256.hash(data: body).map { String(format: "%02x", $0) }.joined()
        let message = "scanit-edit-write-v1\nPUT\n\(url.path)\n\(nonce)\n\(issued)\n\(digest)"
        let signature = try ScanDeletionSecurity.signEditAuthorization(Data(message.utf8))
        var request = URLRequest(url: url)
        request.httpMethod = "PUT"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue(signature, forHTTPHeaderField: "X-ScanIt-Edit-Signature")
        request.setValue(nonce, forHTTPHeaderField: "X-ScanIt-Edit-Nonce")
        request.setValue(String(issued), forHTTPHeaderField: "X-ScanIt-Edit-Time")
        request.httpBody = body
        let (data, response) = try await URLSession.shared.data(for: request)
        let result = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
        return ["status": (response as? HTTPURLResponse)?.statusCode ?? 0, "body": result]
    }
}

struct OwnerApprovalView: View {
    let configuration: ViewerConfiguration?
    @Environment(\.dismiss) private var dismiss
    @State private var code = ""
    @State private var message = ""
    @State private var scanning = false
    @State private var busy = false

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    if DataScannerViewController.isSupported && DataScannerViewController.isAvailable {
                        Button("Escanear QR") { scanning = true }
                    }
                    TextField("Código de edición", text: $code)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    Button("Confirmar edición") {
                        let payload = code.trimmingCharacters(in: .whitespacesAndNewlines)
                        busy = true
                        Task {
                            do {
                                let apiBaseURL: URL
                                if let configuration {
                                    apiBaseURL = configuration.apiBaseURL
                                } else if let value = ServerSettings.effectiveValue(), let url = URL(string: value) {
                                    apiBaseURL = url
                                } else {
                                    throw NSError(domain: "ScanIt", code: 4, userInfo: [
                                        NSLocalizedDescriptionKey: "Configura primero la dirección del backend en Inicio."
                                    ])
                                }
                                try await OwnerEditing.approve(payload, apiBaseURL: apiBaseURL,
                                                               expectedScanID: configuration?.scanID)
                                dismiss()
                            } catch {
                                message = error.localizedDescription
                            }
                            busy = false
                        }
                    }
                    .disabled(busy || code.isEmpty)
                } footer: {
                    Text(configuration == nil
                         ? "Escanea el QR que muestra el visor web. El backend comprobará si este iPhone está vinculado a ese escaneo."
                         : "Escanea el QR que aparece en el visor web del mismo escaneo.")
                }
                Section {
                    Button("Copiar clave pública del iPhone") {
                        do {
                            UIPasteboard.general.string = try ScanDeletionSecurity.publicKeyForNewScan()
                            message = "Clave pública copiada."
                        } catch { message = error.localizedDescription }
                    }
                } footer: {
                    Text("La administración local usa esta clave para vincular escaneos anteriores.")
                }
                if !message.isEmpty { Text(message) }
            }
            .scrollContentBackground(.hidden)
            .background(Theme.background)
            .foregroundStyle(Theme.ink)
            .tint(Theme.primary)
            .navigationTitle("Autorizar web")
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cerrar") { dismiss() } } }
        }
        .preferredColorScheme(.light)
        .environment(\.colorScheme, .light)
        .sheet(isPresented: $scanning) {
            EditQRScanner { value in
                code = value
                scanning = false
            }
        }
    }
}

/// Permite copiar la clave pública aunque todavía no exista ningún escaneo.
/// La clave privada se genera una sola vez y permanece en el llavero del iPhone.
struct DeviceKeySettingsView: View {
    @State private var message: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Seguridad del dispositivo")
                .font(Theme.serif(.headline, weight: .bold))
            Text("Copia la clave pública de este iPhone para vincular escaneos anteriores. Los escaneos nuevos la registran automáticamente.")
                .font(.footnote)
                .foregroundStyle(Theme.muted)
            Button {
                do {
                    UIPasteboard.general.string = try ScanDeletionSecurity.publicKeyForNewScan()
                    message = "Clave pública copiada. Puedes pegarla en el comando de vinculación del backend."
                } catch {
                    message = error.localizedDescription
                }
            } label: {
                Label("Copiar clave pública del iPhone", systemImage: "doc.on.doc")
            }
            .buttonStyle(.scanItSecondary)
            if let message {
                Text(message)
                    .font(.footnote)
                    .foregroundStyle(Theme.primary)
                    .textSelection(.enabled)
            }
            Text("La clave privada nunca se copia ni sale del dispositivo.")
                .font(.caption)
                .foregroundStyle(Theme.muted)
        }
    }
}

private struct EditQRScanner: UIViewControllerRepresentable {
    let onCode: (String) -> Void

    func makeCoordinator() -> Coordinator { Coordinator(onCode: onCode) }

    func makeUIViewController(context: Context) -> DataScannerViewController {
        let scanner = DataScannerViewController(recognizedDataTypes: [.barcode(symbologies: [.qr])],
                                                recognizesMultipleItems: false, isHighlightingEnabled: true)
        scanner.delegate = context.coordinator
        do { try scanner.startScanning() }
        catch {
            scanner.view.backgroundColor = .systemBackground
            let label = UILabel()
            label.text = "Cierra esta vista y pega el código."
            label.translatesAutoresizingMaskIntoConstraints = false
            scanner.view.addSubview(label)
            NSLayoutConstraint.activate([
                label.centerXAnchor.constraint(equalTo: scanner.view.centerXAnchor),
                label.centerYAnchor.constraint(equalTo: scanner.view.centerYAnchor)
            ])
        }
        return scanner
    }

    func updateUIViewController(_ controller: DataScannerViewController, context: Context) {}

    @MainActor
    final class Coordinator: NSObject, DataScannerViewControllerDelegate {
        let onCode: (String) -> Void
        init(onCode: @escaping (String) -> Void) { self.onCode = onCode }

        func dataScanner(_ dataScanner: DataScannerViewController, didAdd addedItems: [RecognizedItem],
                         allItems: [RecognizedItem]) {
            guard case .barcode(let barcode)? = addedItems.first, let code = barcode.payloadStringValue,
                  code.hasPrefix("scanit-edit-v1:") else { return }
            dataScanner.stopScanning()
            onCode(code)
        }
    }
}
#endif
