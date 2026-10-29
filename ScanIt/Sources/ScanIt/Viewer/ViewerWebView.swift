#if os(iOS)
import Observation
import SwiftUI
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

    func handle(_ message: ViewerBridgeMessage) {
        switch message {
        case .ready:
            isReady = true
        case .state(let state, let text):
            loadState = state
            self.message = text
        }
    }

    func fail(setup error: String) {
        setupError = error
        loadState = .error
        message = error
    }
}

/// `WKWebView` con el visor Three.js empaquetado (el mismo de la web, en modo embebido).
///
/// - Sin persistencia: `WKWebsiteDataStore.nonPersistent()` (las URLs prefirmadas no deben quedar en disco).
/// - La navegación se limita al esquema del visor; cualquier otra se cancela.
/// - El puente (`scanitViewer`) solo recibe estados de carga; la configuración se inyecta al inicio.
struct ViewerWebView: UIViewRepresentable {
    let configuration: ViewerConfiguration
    let bridge: ViewerBridge

    func makeCoordinator() -> Coordinator { Coordinator(bridge: bridge) }

    func makeUIView(context: Context) -> WKWebView {
        let webConfiguration = WKWebViewConfiguration()
        webConfiguration.websiteDataStore = .nonPersistent()
        webConfiguration.allowsInlineMediaPlayback = true

        let controller = WKUserContentController()
        controller.add(WeakScriptMessageHandler(context.coordinator), name: "scanitViewer")
        controller.addUserScript(WKUserScript(source: configuration.injectionScript(),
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
        webView.backgroundColor = UIColor(red: 0.078, green: 0.094, blue: 0.122, alpha: 1)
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
        webView.configuration.userContentController.removeScriptMessageHandler(forName: "scanitViewer")
        webView.stopLoading()
    }

    @MainActor
    final class Coordinator: NSObject, WKNavigationDelegate, WKScriptMessageHandler {
        private let bridge: ViewerBridge

        init(bridge: ViewerBridge) { self.bridge = bridge }

        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
            guard let parsed = ViewerBridgeMessage.parse(message.body) else { return }
            bridge.handle(parsed)
        }

        /// Solo se permite navegar dentro del visor; enlaces u otras URLs se cancelan.
        func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                     decisionHandler: @escaping @MainActor (WKNavigationActionPolicy) -> Void) {
            let url = navigationAction.request.url
            let allowed = url?.scheme == ViewerAssets.scheme && url?.host == ViewerAssets.host
            decisionHandler(allowed ? .allow : .cancel)
        }

        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            bridge.fail(setup: "No se pudo cargar el visor 3D: \(error.localizedDescription)")
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            bridge.fail(setup: "No se pudo cargar el visor 3D: \(error.localizedDescription)")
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
    let onClose: () -> Void

    @State private var bridge = ViewerBridge()
    @State private var reloadCount = 0

    var body: some View {
        ZStack(alignment: .topLeading) {
            ViewerWebView(configuration: configuration, bridge: bridge)
                .id(reloadCount)
                .ignoresSafeArea()

            Button(action: onClose) {
                Label("Cerrar", systemImage: "xmark.circle.fill")
                    .labelStyle(.titleAndIcon)
                    .padding(.horizontal, 12)
                    .padding(.vertical, 8)
                    .background(.ultraThinMaterial, in: Capsule())
            }
            .padding(.leading, 12)
            .padding(.top, 8)
            .accessibilityLabel("Cerrar el visor 3D")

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
        .background(Color(red: 0.078, green: 0.094, blue: 0.122))
        .preferredColorScheme(.dark)
    }
}
#endif
