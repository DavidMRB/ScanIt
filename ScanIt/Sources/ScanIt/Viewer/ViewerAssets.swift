import Foundation

/// Lógica pura del esquema propio `scanit-viewer://app/` con el que la app sirve el
/// visor empaquetado (sin servidor y sin `file://`, cuyo origen opaco impediría
/// el CORS). Sin WebKit: se puede razonar y probar por separado.
enum ViewerAssets {
    static let scheme = "scanit-viewer"
    static let host = "app"
    /// Origen del visor: debe figurar en `SCANIT_VIEWER_ORIGINS` (backend y CORS del bucket).
    static let origin = "\(scheme)://\(host)"
    static let entryURL = URL(string: "\(origin)/index.html")!

    /// Convierte la ruta de una petición (`/index.html`, `/assets/app.js`) en una ruta
    /// relativa segura dentro de la carpeta del visor. `nil` si es sospechosa: vacía de
    /// componentes, con `..`, `.`, separadores raros o codificación inválida.
    static func relativePath(forRequestPath requestPath: String) -> String? {
        guard let decoded = requestPath.removingPercentEncoding else { return nil }
        var path = decoded
        while path.hasPrefix("/") { path.removeFirst() }
        if path.isEmpty { return "index.html" }
        let components = path.split(separator: "/", omittingEmptySubsequences: false).map(String.init)
        for component in components {
            if component.isEmpty || component == "." || component == ".." { return nil }
            if component.contains("\\") || component.contains(":") || component.contains("\0") { return nil }
        }
        return components.joined(separator: "/")
    }

    /// `Content-Type` por extensión. Desconocida → `application/octet-stream`.
    static func mimeType(forPath path: String) -> String {
        switch (path as NSString).pathExtension.lowercased() {
        case "html": return "text/html; charset=utf-8"
        case "js", "mjs": return "text/javascript; charset=utf-8"
        case "css": return "text/css; charset=utf-8"
        case "json": return "application/json; charset=utf-8"
        case "svg": return "image/svg+xml"
        case "png": return "image/png"
        case "ico": return "image/x-icon"
        case "woff2": return "font/woff2"
        case "txt": return "text/plain; charset=utf-8"
        default: return "application/octet-stream"
        }
    }

    /// Plantilla de CSP empaquetada con el visor (`web/native/csp.txt`, la misma que se prueba en Chromium).
    /// `{{SELF}}` es el esquema propio y `{{API_ORIGIN}}` el origen del backend.
    static func contentSecurityPolicy(template: String, apiOrigin: String) -> String {
        template
            .trimmingCharacters(in: .whitespacesAndNewlines)
            .replacingOccurrences(of: "{{SELF}}", with: "\(scheme):")
            .replacingOccurrences(of: "{{API_ORIGIN}}", with: apiOrigin)
    }

    /// Cabeceras de cada respuesta. Sin caché: el visor no debe dejar nada en disco.
    static func headers(path: String, byteCount: Int, contentSecurityPolicy: String) -> [String: String] {
        [
            "Content-Type": mimeType(forPath: path),
            "Content-Length": String(byteCount),
            "Cache-Control": "no-store",
            "Content-Security-Policy": contentSecurityPolicy,
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
        ]
    }
}
