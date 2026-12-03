#if os(iOS)
import Observation
import SwiftUI
import UIKit
import WebKit

/// Errores explícitos al preparar el visor.
enum ViewerSetupError: Error, Sendable, Equatable {
    /// El visor web no está empaquetado: falta ejecutar `scripts/build-viewer.sh`.
    case viewerNotBundled
    case contentPolicyMissing
}

/// Sirve el visor empaquetado en `scanit-viewer://app/`. Solo lee archivos de la
/// carpeta `Viewer` del bundle y añade las cabeceras de seguridad (CSP incluida).
final class ViewerSchemeHandler: NSObject, WKURLSchemeHandler {
    private let root: URL
    private let policy: String

    /// - Throws: `ViewerSetupError` si el visor no está empaquetado.
    init(configuration: ViewerConfiguration, bundle: Bundle = .module) throws {
        guard let resources = bundle.resourceURL else { throw ViewerSetupError.viewerNotBundled }
        let root = resources.appendingPathComponent("Viewer", isDirectory: true).standardizedFileURL
        guard FileManager.default.fileExists(atPath: root.appendingPathComponent("index.html").path) else {
            throw ViewerSetupError.viewerNotBundled
        }
        guard let template = try? String(contentsOf: root.appendingPathComponent("csp.txt"), encoding: .utf8) else {
            throw ViewerSetupError.contentPolicyMissing
        }
        self.root = root
        self.policy = ViewerAssets.contentSecurityPolicy(template: template, apiOrigin: configuration.apiOrigin)
        super.init()
    }

    func webView(_ webView: WKWebView, start urlSchemeTask: WKURLSchemeTask) {
        guard let url = urlSchemeTask.request.url, url.scheme == ViewerAssets.scheme, url.host == ViewerAssets.host,
              let relative = ViewerAssets.relativePath(forRequestPath: url.path) else {
            respond(urlSchemeTask, status: 404, path: "error.txt", body: Data("No encontrado".utf8))
            return
        }
        let file = root.appendingPathComponent(relative).standardizedFileURL
        // Defensa en profundidad: aunque la ruta ya se validó, el archivo debe quedar dentro de la carpeta.
        guard file.path.hasPrefix(root.path + "/"), let data = try? Data(contentsOf: file) else {
            respond(urlSchemeTask, status: 404, path: "error.txt", body: Data("No encontrado".utf8))
            return
        }
        respond(urlSchemeTask, status: 200, path: relative, body: data)
    }

    func webView(_ webView: WKWebView, stop urlSchemeTask: WKURLSchemeTask) {}

    private func respond(_ task: WKURLSchemeTask, status: Int, path: String, body: Data) {
        let headers = ViewerAssets.headers(path: path, byteCount: body.count, contentSecurityPolicy: policy)
        guard let url = task.request.url,
              let response = HTTPURLResponse(url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: headers) else {
            task.didFailWithError(URLError(.badServerResponse))
            return
        }
        task.didReceive(response)
        task.didReceive(body)
        task.didFinish()
    }
}

/// Estado del visor que la interfaz nativa observa (lo alimenta el puente del visor web).
@MainActor
@Observable
final class ViewerBridge {
    private(set) var isReady = false
    private(set) var loadState: ViewerLoadState = .idle
    private(set) var message = ""
    /// Fallo nativo previo a la carga (visor no empaquetado, etc.).
    private(set) var setupError: String?
    var exportError: String?

    func handle(_ message: ViewerBridgeMessage) {
        switch message {
        case .ready:
            isReady = true
        case .state(let state, let text):
            loadState = state
            self.message = text
        case .thumbnail, .finishes, .closeViewer, .authorizeViewer:
            break
        }
    }

    func fail(setup error: String) {
        setupError = error
        failLoading(error)
    }

    func failLoading(_ error: String) {
        isReady = false
        loadState = .error
        message = error
    }
}

/// `WKWebView` con el visor Three.js empaquetado (el mismo de la web, en modo embebido).
///
/// - Sin persistencia: `WKWebsiteDataStore.nonPersistent()` (las URLs prefirmadas no deben quedar en disco).
/// - La navegación se limita al esquema del visor; cualquier otra se cancela.
/// - El puente recibe estados de carga y, cuando se solicita, una miniatura del modelo.
struct ViewerWebView: UIViewRepresentable {
    let configuration: ViewerConfiguration
    let bridge: ViewerBridge
    var onThumbnail: ((Data) -> Void)? = nil
    var onClose: () -> Void
    var onAuthorize: () -> Void
    var onExport: ((URL) -> Void)? = nil

    func makeCoordinator() -> Coordinator {
        Coordinator(bridge: bridge, configuration: configuration, onThumbnail: onThumbnail,
                    onClose: onClose, onAuthorize: onAuthorize, onExport: onExport)
    }

    func makeUIView(context: Context) -> WKWebView {
        let webConfiguration = WKWebViewConfiguration()
        webConfiguration.websiteDataStore = .nonPersistent()
        webConfiguration.allowsInlineMediaPlayback = true

        let controller = WKUserContentController()
        controller.add(WeakScriptMessageHandler(context.coordinator), name: "scanitViewer")
        controller.addScriptMessageHandler(context.coordinator, contentWorld: .page, name: "scanitEdit")
        controller.addUserScript(WKUserScript(source: configuration.injectionScript(captureThumbnail: onThumbnail != nil),
                                              injectionTime: .atDocumentStart, forMainFrameOnly: true))
        webConfiguration.userContentController = controller

        do {
            webConfiguration.setURLSchemeHandler(try ViewerSchemeHandler(configuration: configuration),
                                                 forURLScheme: ViewerAssets.scheme)
        } catch ViewerSetupError.viewerNotBundled {
            bridge.fail(setup: "El visor 3D no está incluido en la app. Ejecuta scripts/build-viewer.sh y recompila.")
        } catch {
            bridge.fail(setup: "No se pudo preparar el visor 3D: \(error)")
        }

        let webView = WKWebView(frame: .zero, configuration: webConfiguration)
        webView.navigationDelegate = context.coordinator
        webView.isOpaque = false
        webView.backgroundColor = UIColor(red: 0.169, green: 0.188, blue: 0.212, alpha: 1)
        webView.scrollView.backgroundColor = webView.backgroundColor
        webView.scrollView.isScrollEnabled = false
        webView.scrollView.bounces = false
        webView.scrollView.contentInsetAdjustmentBehavior = .never
        webView.allowsLinkPreview = false
        #if DEBUG
        if #available(iOS 16.4, *) { webView.isInspectable = true }
        #endif
        if bridge.setupError == nil {
            webView.load(URLRequest(url: ViewerAssets.entryURL))
        }
        return webView
    }

    func updateUIView(_ webView: WKWebView, context: Context) {}

    static func dismantleUIView(_ webView: WKWebView, coordinator: Coordinator) {
        webView.navigationDelegate = nil
        webView.configuration.userContentController.removeScriptMessageHandler(forName: "scanitViewer")
        webView.configuration.userContentController.removeScriptMessageHandler(forName: "scanitEdit", contentWorld: .page)
        webView.stopLoading()
    }

    @MainActor
    final class Coordinator: NSObject, WKNavigationDelegate, WKScriptMessageHandler, WKScriptMessageHandlerWithReply, WKDownloadDelegate {
        private let bridge: ViewerBridge
        private let configuration: ViewerConfiguration
        private let onThumbnail: ((Data) -> Void)?
        private let onClose: () -> Void
        private let onAuthorize: () -> Void
        private let onExport: ((URL) -> Void)?
        private var exportDestinations: [ObjectIdentifier: URL] = [:]

        init(bridge: ViewerBridge, configuration: ViewerConfiguration, onThumbnail: ((Data) -> Void)?,
             onClose: @escaping () -> Void, onAuthorize: @escaping () -> Void, onExport: ((URL) -> Void)?) {
            self.bridge = bridge
            self.configuration = configuration
            self.onThumbnail = onThumbnail
            self.onClose = onClose
            self.onAuthorize = onAuthorize
            self.onExport = onExport
        }

        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
            guard message.frameInfo.isMainFrame, let parsed = ViewerBridgeMessage.parse(message.body) else { return }
            switch parsed {
            case .closeViewer:
                if isViewerPage(message.webView?.url) { onClose() }
            case .authorizeViewer:
                if isViewerPage(message.webView?.url), bridge.loadState == .loaded { onAuthorize() }
            case .thumbnail(let data): onThumbnail?(data)
            case .finishes(let data): configuration.saveFinishes(data)
            default: bridge.handle(parsed)
            }
        }

        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                                   replyHandler: @escaping @MainActor @Sendable (Any?, String?) -> Void) {
            guard message.name == "scanitEdit", message.frameInfo.isMainFrame,
                  isViewerPage(message.webView?.url),
                  let payload = message.body as? String else {
                replyHandler(nil, "La solicitud de guardado no es válida.")
                return
            }
            Task {
                do { replyHandler(try await OwnerEditing.saveFinish(payload, configuration: configuration), nil) }
                catch { replyHandler(nil, error.localizedDescription) }
            }
        }

        /// Solo se permite navegar dentro del visor; enlaces u otras URLs se cancelan.
        func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                     decisionHandler: @escaping @MainActor (WKNavigationActionPolicy) -> Void) {
            let url = navigationAction.request.url
            // En la primera navegación WebKit puede entregar un marco de origen
            // sin NSURLRequest. El puente a URLRequest de Swift aborta en ese caso.
            if navigationAction.shouldPerformDownload, navigationAction.sourceFrame.isMainFrame, url?.scheme == "blob",
               isViewerPage(webView.url), onExport != nil {
                decisionHandler(.download)
                return
            }
            decisionHandler(isViewerPage(url) ? .allow : .cancel)
        }

        private func isViewerPage(_ url: URL?) -> Bool {
            url?.scheme == ViewerAssets.scheme && url?.host == ViewerAssets.host
        }

        func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
            download.delegate = self
        }

        func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
                      suggestedFilename: String, completionHandler: @escaping @MainActor @Sendable (URL?) -> Void) {
            do {
                let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
                try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: false)
                let file = directory.appendingPathComponent("\(configuration.scanID)-acabados.glb")
                exportDestinations[ObjectIdentifier(download)] = file
                completionHandler(file)
            } catch {
                bridge.exportError = "No se pudo preparar el archivo GLB."
                completionHandler(nil)
            }
        }

        func downloadDidFinish(_ download: WKDownload) {
            if let file = exportDestinations.removeValue(forKey: ObjectIdentifier(download)) {
                onExport?(file)
            }
        }

        func download(_ download: WKDownload, didFailWithError error: any Error, resumeData: Data?) {
            if let file = exportDestinations.removeValue(forKey: ObjectIdentifier(download)) {
                try? FileManager.default.removeItem(at: file.deletingLastPathComponent())
            }
            bridge.exportError = "No se pudo descargar el GLB. Vuelve a intentar la exportación."
        }

        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            bridge.fail(setup: "No se pudo cargar el visor 3D: \(error.localizedDescription)")
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            bridge.fail(setup: "No se pudo cargar el visor 3D: \(error.localizedDescription)")
        }

        func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
            bridge.failLoading("El proceso del visor 3D se cerró. Pulsa Reintentar para volver a abrir el modelo.")
        }
    }
}

/// `WKUserContentController` retiene a su manejador; sin este intermediario débil se crearía
/// un ciclo de retención con el `Coordinator`.
@MainActor
private final class WeakScriptMessageHandler: NSObject, WKScriptMessageHandler {
    private weak var target: WKScriptMessageHandler?

    init(_ target: WKScriptMessageHandler) { self.target = target }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        target?.userContentController(controller, didReceive: message)
    }
}

/// Pantalla completa con el visor, un botón para cerrar y el estado de carga/errores nativo.
struct ViewerScreen: View {
    let configuration: ViewerConfiguration
    var onThumbnail: ((Data) -> Void)? = nil
    let onClose: () -> Void

    @State private var bridge = ViewerBridge()
    @State private var reloadCount = 0
    @State private var exported: ModelExport?
    @State private var exportDirectory: URL?
    @State private var showOwnerApproval = false

    var body: some View {
        ZStack(alignment: .topLeading) {
            ViewerWebView(configuration: configuration, bridge: bridge, onThumbnail: reloadCount == 0 ? onThumbnail : nil,
                          onClose: onClose, onAuthorize: { showOwnerApproval = true }) { url in
                exportDirectory = url.deletingLastPathComponent()
                exported = ModelExport(url: url)
            }
                .id(reloadCount)
                .ignoresSafeArea()

            if !bridge.isReady {
                Button(action: onClose) {
                    Label("Cerrar", systemImage: "xmark.circle.fill")
                        .padding(.horizontal, 12)
                        .padding(.vertical, 8)
                        .background(.ultraThinMaterial, in: Capsule())
                }
                .accessibilityLabel("Cerrar el visor 3D")
                .frame(maxWidth: .infinity, alignment: .trailing)
                .padding(.trailing, 12)
                .padding(.top, 8)
            }

            if bridge.loadState == .error {
                VStack(spacing: 12) {
                    Text("No se pudo mostrar el modelo").font(.headline)
                    Text(bridge.message).font(.footnote).multilineTextAlignment(.center)
                    // Reintentar vuelve a cargar el visor, que pide URLs prefirmadas nuevas al backend.
                    if bridge.setupError == nil {
                        Button("Reintentar") {
                            bridge = ViewerBridge()
                            reloadCount += 1
                        }
                        .buttonStyle(.borderedProminent)
                    }
                }
                .padding()
                .frame(maxWidth: .infinity)
                .background(.regularMaterial)
                .frame(maxHeight: .infinity, alignment: .bottom)
            }
        }
        .background(Color(red: 0.169, green: 0.188, blue: 0.212))
        .preferredColorScheme(.dark)
        .sheet(item: $exported, onDismiss: cleanExport) { file in
            ModelShareSheet(url: file.url)
        }
        .sheet(isPresented: $showOwnerApproval) { OwnerApprovalView(configuration: configuration) }
        .alert("Exportar GLB", isPresented: Binding(
            get: { bridge.exportError != nil }, set: { if !$0 { bridge.exportError = nil } }
        )) {
            Button("Aceptar", role: .cancel) { bridge.exportError = nil }
        } message: {
            Text(bridge.exportError ?? "")
        }
    }

    private func cleanExport() {
        if let exportDirectory { try? FileManager.default.removeItem(at: exportDirectory) }
        exportDirectory = nil
    }
}

private struct ModelExport: Identifiable {
    let url: URL
    var id: URL { url }
}

private struct ModelShareSheet: UIViewControllerRepresentable {
    let url: URL

    func makeUIViewController(context: Context) -> UIActivityViewController {
        UIActivityViewController(activityItems: [url], applicationActivities: nil)
    }

    func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
}
#endif
