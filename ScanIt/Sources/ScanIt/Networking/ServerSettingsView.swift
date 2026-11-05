import SwiftUI

/// Dirección del backend editable desde la app, con "Probar conexión". Se guarda en
/// el iPhone; el valor inicial es `SCANIT_API_BASE_URL` del Info.plist.
struct ServerSettingsView: View {
    @State private var text = ""
    @State private var testing = false
    @State private var result: Result?
    @State private var usingSaved = ServerSettings.savedValue() != nil

    private struct Result {
        let ok: Bool
        let message: String
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Servidor (backend)").font(.headline)
            Text("Dirección del PC en tu red local, p. ej. 192.168.1.15:8000. Cámbiala aquí si la IP del PC cambia; no hace falta recompilar.")
                .font(.footnote)
                .foregroundStyle(.secondary)
            TextField("192.168.1.15:8000", text: $text)
                .textFieldStyle(.roundedBorder)
                .keyboardType(.URL)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
            HStack {
                Button { Task { await test() } } label: {
                    if testing { ProgressView() } else { Text("Probar conexión") }
                }
                .buttonStyle(.borderedProminent)
                .disabled(testing)
                Button("Guardar", action: save)
                    .buttonStyle(.bordered)
                    .disabled(testing)
                if usingSaved {
                    Button("Restaurar", action: restore)
                        .buttonStyle(.bordered)
                        .disabled(testing)
                }
            }
            if let result {
                Text(result.message)
                    .font(.footnote)
                    .foregroundStyle(result.ok ? Color.green : Color.red)
            }
            Text(usingSaved ? "Usando la dirección guardada en este iPhone." : "Usando la dirección del Info.plist.")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
        .onAppear {
            if text.isEmpty { text = ServerSettings.effectiveValue() ?? "" }
        }
    }

    /// Prueba la dirección escrita (aunque no esté guardada) con `GET /health`.
    private func test() async {
        result = nil
        let normalized: String
        do {
            normalized = try ServerSettings.normalize(text)
        } catch let error as ServerSettings.ValidationError {
            result = Result(ok: false, message: ServerSettings.message(for: error))
            return
        } catch {
            result = Result(ok: false, message: "\(error)")
            return
        }
        testing = true
        defer { testing = false }
        do {
            let health = try await ScanItAPIClient(baseURLString: normalized).checkHealth()
            result = Result(ok: true, message: "Conexión correcta con \(normalized) (backend \(health.version)). Pulsa Guardar para usarla.")
        } catch ScanItAPIError.server(let status, _) {
            result = Result(ok: false, message: "\(normalized) responde (\(status)), pero no es el backend de ScanIt. Revisa la IP y el puerto.")
        } catch {
            result = Result(ok: false, message: ScanProcessingFlow.failure(for: error).message)
        }
    }

    private func save() {
        do {
            text = try ServerSettings.save(text)
            usingSaved = true
            result = Result(ok: true, message: "Guardada. Se usará en la subida, el visor 3D y la hoja de marcadores.")
        } catch let error as ServerSettings.ValidationError {
            result = Result(ok: false, message: ServerSettings.message(for: error))
        } catch {
            result = Result(ok: false, message: "\(error)")
        }
    }

    private func restore() {
        ServerSettings.reset()
        usingSaved = false
        text = ServerSettings.effectiveValue() ?? ""
        result = Result(ok: true, message: "Restaurada la dirección del Info.plist.")
    }
}
