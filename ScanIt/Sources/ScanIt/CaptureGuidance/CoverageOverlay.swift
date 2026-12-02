#if os(iOS)
import ARKit
import SceneKit
import SwiftUI

/// Umbrales de la capa de cobertura sobre la cámara. Ajustables; no forman parte
/// del paquete de captura ni del contrato con el backend.
struct CoverageOverlayConfiguration: Sendable {
    /// Lado de cada celda pintada sobre un plano, en metros.
    var cellSizeMeters: Float = 0.3
    /// Rayos por frame aceptado (cuadrícula sobre la imagen). Más rayos = menos huecos
    /// a distancia, a cambio de más trabajo en el hilo principal.
    var rayColumns = 16
    var rayRows = 12
    /// Margen sin rayos en cada borde de la imagen (fracción 0...0.5).
    var imageMarginFraction: Float = 0.08
    /// Impactos más lejanos no se pintan: la posición del plano pierde fiabilidad.
    var maxHitDistanceMeters: Float = 8
    var cellOpacity: CGFloat = 0.45
    /// `true`: los rayos también impactan la prolongación infinita de cada plano detectado.
    /// Pinta paredes cuyo polígono ARKit aún no ha extendido hasta ahí, a costa de poder
    /// marcar un hueco (puerta, ventana) que cae sobre el mismo plano. `false`: solo
    /// la geometría ya detectada.
    var usePlaneExtension = true
    /// Cuando ARKit detecta un plano nuevo se repintan los últimos frames aceptados, porque
    /// lo que se vio antes de que existiera el plano no se pudo pintar entonces.
    var remarkFrameLimit = 30
    /// Separación mínima entre repintados, en segundos.
    var remarkMinInterval: TimeInterval = 2
}

/// Contadores para saber en qué punto falla la capa cuando no se ven celdas.
struct CoverageDiagnostics: Sendable {
    var planeAnchors = 0
    var paintedCells = 0
    var framesMarked = 0
    var lastRays = 0
    var lastRayHits = 0
}

/// Pinta sobre planos detectados por ARKit (paredes, suelo, techo) las zonas que
/// vieron los frames **aceptados** por `FrameSelector`.
///
/// Sin LiDAR no hay profundidad por píxel. Por eso cada frame aceptado lanza una
/// cuadrícula de rayos desde la cámara y solo se pintan los impactos contra
/// `existingPlaneGeometry`. Objetos o muebles que ARKit no detectó como plano no se
/// pintan, y los rayos que no impactan un plano se omiten (sin estimaciones).
///
/// Las celdas son hijas del nodo de su `ARPlaneAnchor` y usan sus coordenadas
/// locales (plano en XZ, normal +Y); así siguen al ancla si ARKit la refina. Si
/// ARKit elimina o fusiona un plano, sus celdas desaparecen con él.
///
/// Geometría del rayo: `capturedImage` está en orientación del sensor, así que la
/// dirección en cámara ARKit (x derecha, y arriba, -z adelante) es
/// `((u - cx)/fx, -(v - cy)/fy, -1)` y se pasa a mundo con la rotación de
/// `cameraTransform`.
final class CoverageOverlay: NSObject, ARSCNViewDelegate, @unchecked Sendable {
    private struct CellKey: Hashable {
        let anchor: UUID
        let i: Int
        let j: Int
    }

    let configuration: CoverageOverlayConfiguration
    private let lock = NSLock()
    private var anchorNodes: [UUID: SCNNode] = [:]
    private var cells: [CellKey: SCNNode] = [:]
    private let cellMaterial: SCNMaterial
    private var framesMarked = 0
    private var lastRays = 0
    private var lastRayHits = 0
    private var recentAccepted: [CapturedFrameMetadata] = []
    private var needsRemark = false
    private var lastRemark = Date.distantPast

    var diagnostics: CoverageDiagnostics {
        lock.withLock {
            CoverageDiagnostics(planeAnchors: anchorNodes.count, paintedCells: cells.count,
                                framesMarked: framesMarked, lastRays: lastRays, lastRayHits: lastRayHits)
        }
    }

    init(configuration: CoverageOverlayConfiguration = CoverageOverlayConfiguration()) {
        self.configuration = configuration
        let material = SCNMaterial()
        material.lightingModel = .constant
        material.diffuse.contents = UIColor(Theme.primarySoft).withAlphaComponent(configuration.cellOpacity)
        material.isDoubleSided = true
        material.writesToDepthBuffer = false
        cellMaterial = material
        super.init()
    }

    // MARK: - ARSCNViewDelegate

    func renderer(_ renderer: SCNSceneRenderer, didAdd node: SCNNode, for anchor: ARAnchor) {
        guard anchor is ARPlaneAnchor else { return }
        lock.withLock {
            anchorNodes[anchor.identifier] = node
            needsRemark = true
        }
    }

    func renderer(_ renderer: SCNSceneRenderer, didRemove node: SCNNode, for anchor: ARAnchor) {
        guard anchor is ARPlaneAnchor else { return }
        let id = anchor.identifier
        lock.withLock {
            anchorNodes[id] = nil
            cells = cells.filter { $0.key.anchor != id }
        }
    }

    // MARK: - Cobertura

    /// Borra las celdas pintadas (nuevo escaneo).
    func reset() {
        let nodes: [SCNNode] = lock.withLock {
            let all = Array(cells.values)
            cells.removeAll()
            recentAccepted.removeAll()
            needsRemark = false
            return all
        }
        nodes.forEach { $0.removeFromParentNode() }
    }

    /// Pinta lo que vio un frame aceptado. Debe llamarse en el hilo principal.
    @MainActor
    func mark(metadata m: CapturedFrameMetadata, session: ARSession) {
        lock.withLock {
            recentAccepted.append(m)
            if recentAccepted.count > configuration.remarkFrameLimit { recentAccepted.removeFirst() }
        }
        paint(m, session: session)
    }

    /// Si apareció un plano nuevo desde el último repintado, vuelve a pintar los últimos
    /// frames aceptados. Se llama desde la interfaz con cada actualización de estado.
    @MainActor
    func remarkIfNeeded(session: ARSession) {
        let frames: [CapturedFrameMetadata] = lock.withLock {
            guard needsRemark, Date().timeIntervalSince(lastRemark) >= configuration.remarkMinInterval else { return [] }
            needsRemark = false
            lastRemark = Date()
            return recentAccepted
        }
        frames.forEach { paint($0, session: session) }
    }

    @MainActor
    private func paint(_ m: CapturedFrameMetadata, session: ARSession) {
        let t = m.cameraTransform, k = m.intrinsics
        guard t.count == 16, k.count == 9 else { return }
        let fx = k[0], fy = k[4], cx = k[6], cy = k[7]
        guard fx > 0, fy > 0 else { return }

        let c = configuration
        let origin = SIMD3<Float>(t[12], t[13], t[14])
        let right = SIMD3<Float>(t[0], t[1], t[2])
        let up = SIMD3<Float>(t[4], t[5], t[6])
        let back = SIMD3<Float>(t[8], t[9], t[10])
        let margin = max(0, min(0.45, c.imageMarginFraction))
        let w = Float(m.imageWidth), h = Float(m.imageHeight)
        let target: ARRaycastQuery.Target = c.usePlaneExtension ? .existingPlaneInfinite : .existingPlaneGeometry
        var rays = 0, hits = 0
        defer {
            lock.withLock {
                framesMarked += 1
                lastRays = rays
                lastRayHits = hits
            }
        }

        for row in 0..<c.rayRows {
            for col in 0..<c.rayColumns {
                let u = w * (margin + (1 - 2 * margin) * (Float(col) + 0.5) / Float(c.rayColumns))
                let v = h * (margin + (1 - 2 * margin) * (Float(row) + 0.5) / Float(c.rayRows))
                let dx = (u - cx) / fx
                let dy = -(v - cy) / fy
                let direction = simd_normalize(right * dx + up * dy - back)
                let query = ARRaycastQuery(origin: origin, direction: direction,
                                           allowing: target, alignment: .any)
                rays += 1
                guard let hit = session.raycast(query).first,
                      let plane = hit.anchor as? ARPlaneAnchor else { continue }
                let p = hit.worldTransform.columns.3
                let position = SIMD3<Float>(p.x, p.y, p.z)
                guard simd_distance(origin, position) <= c.maxHitDistanceMeters else { continue }
                hits += 1
                addCell(at: position, plane: plane)
            }
        }
    }

    @MainActor
    private func addCell(at world: SIMD3<Float>, plane: ARPlaneAnchor) {
        let size = configuration.cellSizeMeters
        let local = simd_mul(plane.transform.inverse, SIMD4<Float>(world.x, world.y, world.z, 1))
        let key = CellKey(anchor: plane.identifier, i: Int((local.x / size).rounded(.down)),
                          j: Int((local.z / size).rounded(.down)))
        let parent: SCNNode? = lock.withLock { cells[key] == nil ? anchorNodes[plane.identifier] : nil }
        // Sin nodo del ancla aún: no se registra la celda y se reintenta en el siguiente frame.
        guard let parent else { return }

        let geometry = SCNPlane(width: CGFloat(size * 0.94), height: CGFloat(size * 0.94))
        geometry.materials = [cellMaterial]
        let node = SCNNode(geometry: geometry)
        node.eulerAngles.x = -.pi / 2   // SCNPlane está en XY; el plano del ancla es XZ
        node.position = SCNVector3((Float(key.i) + 0.5) * size, 0.002, (Float(key.j) + 0.5) * size)
        parent.addChildNode(node)
        lock.withLock { cells[key] = node }
    }
}
#endif
