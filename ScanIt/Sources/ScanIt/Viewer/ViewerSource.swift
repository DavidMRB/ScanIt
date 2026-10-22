import Foundation

/// Origen de los artefactos que carga el visor Three.js en `WKWebView`
/// (Tasks 013/014). Ambas URLs apuntan a Firebase Storage.
struct ViewerSource: Sendable {
    let modelURL: URL
    let resultURL: URL
}
