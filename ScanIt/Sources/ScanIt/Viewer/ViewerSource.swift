import Foundation

/// Origen de los artefactos que carga el visor Three.js en `WKWebView`
/// (Tasks 013/014). Ambas son URLs prefirmadas de Cloudflare R2 (bucket privado) que genera
/// el backend bajo demanda en `GET /models` y que caducan: no se guardan.
struct ViewerSource: Sendable {
    let modelURL: URL
    let resultURL: URL
}
