#if os(iOS)
import ARKit
import AVFoundation
import CoreImage
import Observation
import SwiftUI

/// Captura continua sobre una única `ARSession`: la misma sesión alimenta el
/// preview (`ARPreviewView`) y los frames. No existe `AVCaptureSession`;
/// `AVCaptureDevice` solo se usa para el permiso.
///
/// Los frames llegan en una cola serie propia (no la principal). Calidad,
/// selección y codificación JPEG ocurren en otra cola serie, con tope de
/// frames en espera. Solo los frames aceptados por `FrameSelector` se guardan.
@MainActor
@Observable
final class ARFrameCapture: FrameCapturing {
    let session = ARSession()
    let configuration: CaptureConfiguration
    let guidance = CaptureGuidanceState()
    /// Zonas de planos vistas por frames aceptados, dibujadas sobre el preview.
    let coverage = CoverageOverlay()
    /// Si se solicita altura, el techo es requisito de captura (MVP-SCOPE §6).
    var requiresHeight = true
    /// Con "Usar referencia", la captura empieza por la etapa de marcadores ArUco.
    var startsWithReference = false

    private(set) var isRunning = false
    private(set) var receivedFrameCount = 0
    private(set) var droppedFrameCount = 0
    private(set) var trackingState = "not_available"
    private(set) var lastError: CaptureError?

    @ObservationIgnored private var ingestor: FrameIngestor?

    init(configuration: CaptureConfiguration = CaptureConfiguration()) {
        self.configuration = configuration
    }

    var acceptedFrames: [CandidateFrame] { ingestor?.store.candidates ?? [] }

    func start() async throws {
        lastError = nil
        do {
            try await requireCameraPermission()
            guard ARWorldTrackingConfiguration.isSupported else {
                throw CaptureError.worldTrackingUnsupported
            }
            ingestor?.store.removeAll()
            let ingestor = try FrameIngestor(configuration: configuration, requiresHeight: requiresHeight,
                                             initialStage: startsWithReference ? .reference : .room) { [weak self] event in
                Task { @MainActor in self?.apply(event) }
            }
            self.ingestor = ingestor
            receivedFrameCount = 0
            droppedFrameCount = 0
            guidance.reset()
            coverage.reset()
            session.delegate = ingestor
            session.delegateQueue = ingestor.queue
            // La detección de planos solo alimenta la capa de cobertura; no cambia los frames.
            let worldConfiguration = ARWorldTrackingConfiguration()
            worldConfiguration.planeDetection = [.horizontal, .vertical]
            session.run(worldConfiguration, options: [.resetTracking, .removeExistingAnchors])
            isRunning = true
        } catch let error as CaptureError {
            lastError = error
            throw error
        }
    }

    func stop() {
        session.pause()
        isRunning = false
        ingestor?.finish()
    }

    func resume(additionalPass: Bool = false) {
        guard let ingestor, let configuration = session.configuration, !isRunning else { return }
        lastError = nil
        if additionalPass { ingestor.beginAdditionalPass() }
        session.run(configuration)
        isRunning = true
    }

    /// Termina la etapa de marcadores y sigue con la habitación en la misma
    /// `ARSession` (no se reinicia el tracking: el mundo ARKit es el mismo).
    func beginRoomStage() {
        ingestor?.beginRoomStage()
    }

    private func requireCameraPermission() async throws {
        switch AVCaptureDevice.authorizationStatus(for: .video) {
        case .authorized:
            return
        case .notDetermined:
            if await AVCaptureDevice.requestAccess(for: .video) { return }
            throw CaptureError.cameraPermissionDenied
        default:
            throw CaptureError.cameraPermissionDenied
        }
    }

    private func apply(_ event: FrameIngestor.Event) {
        switch event {
        case .stats(let received, let dropped, let tracking, let snapshot):
            receivedFrameCount = received
            droppedFrameCount = dropped
            trackingState = tracking
            guidance.update(snapshot)
            coverage.remarkIfNeeded(session: session)
        case .accepted(let metadata):
            coverage.mark(metadata: metadata, session: session)
        case .failure(let error):
            lastError = error
            if case .sessionFailed = error { isRunning = false }
        }
    }
}

/// Receptor de `ARFrame` fuera del hilo principal.
private final class FrameIngestor: NSObject, ARSessionDelegate, @unchecked Sendable {
    enum Event: Sendable {
        case stats(received: Int, dropped: Int, tracking: String, snapshot: GuidanceSnapshot)
        /// Frame aceptado y guardado; la interfaz pinta lo que vio en la cobertura.
        case accepted(CapturedFrameMetadata)
        case failure(CaptureError)
    }

    let queue = DispatchQueue(label: "scanit.arcapture.frames", qos: .userInitiated)
    let store: CandidateFrameStore
    private let config: CaptureConfiguration
    private let selector: FrameSelector
    private let report: @Sendable (Event) -> Void
    /// Serie: la selección depende del orden de los frames.
    private let processing = DispatchQueue(label: "scanit.arcapture.process", qos: .utility)
    private let ciContext = CIContext()
    private let lock = NSLock()
    private var received = 0
    private var dropped = 0
    private var inFlight = 0
    private var lastEvaluatedTimestamp: TimeInterval = -.infinity
    private var tracking = "not_available"

    init(configuration: CaptureConfiguration, requiresHeight: Bool, initialStage: CaptureStage,
         report: @escaping @Sendable (Event) -> Void) throws {
        config = configuration
        self.report = report
        selector = FrameSelector(configuration: configuration.selection, requiresHeight: requiresHeight,
                                 initialStage: initialStage)
        store = try CandidateFrameStore()
        super.init()
    }

    func session(_ session: ARSession, didUpdate frame: ARFrame) {
        let state = Self.trackingName(frame.camera.trackingState)
        let take: Bool = lock.withLock {
            received += 1
            tracking = state
            guard frame.timestamp - lastEvaluatedTimestamp >= config.candidateInterval else { return false }
            guard inFlight < config.maxInFlight else {
                dropped += 1
                return false
            }
            lastEvaluatedTimestamp = frame.timestamp
            inFlight += 1
            return true
        }
        if take {
            // Metadatos e imagen salen del mismo ARFrame. El pixel buffer se
            // retiene solo durante la evaluación para no agotar el pool de ARKit.
            let metadata = Self.metadata(from: frame, trackingState: state)
            nonisolated(unsafe) let buffer = frame.capturedImage
            processing.async { [self] in
                process(buffer, metadata: metadata)
            }
        }
        publishStats(force: false)
    }

    func session(_ session: ARSession, didFailWithError error: Error) {
        report(.failure(.sessionFailed(error.localizedDescription)))
    }

    /// En la cola de evaluación, para que los frames ya encolados se asignen a la
    /// etapa en la que se capturaron.
    func beginRoomStage() {
        processing.async { [self] in
            selector.beginRoomStage()
            publishStats(force: true)
        }
    }

    func beginAdditionalPass() {
        processing.async { [self] in
            selector.beginAdditionalPass()
        }
    }

    /// Cierra la evaluación pendiente, escribe el log de la heurística y
    /// publica el estado final.
    func finish() {
        processing.async { [self] in
            do {
                try store.writeSelectionLog(selector.log)
            } catch {
                report(.failure(.storageUnavailable(error.localizedDescription)))
            }
            publishStats(force: true)
        }
    }

    private func process(_ buffer: CVPixelBuffer, metadata: CapturedFrameMetadata) {
        defer { lock.withLock { inFlight -= 1 } }
        let (luma, w, h) = Self.lumaThumbnail(buffer, width: config.selection.qualityImageWidth)
        let quality = FrameQualityAssessor.assess(luma: luma, width: w, height: h)
        guard case .accepted(let zone) = selector.evaluate(metadata: metadata, quality: quality) else { return }

        let url = store.imageURL(for: metadata.frameID)
        do {
            guard let colorSpace = CGColorSpace(name: CGColorSpace.sRGB) else {
                throw CaptureError.storageUnavailable("sRGB no disponible")
            }
            let options = [kCGImageDestinationLossyCompressionQuality as CIImageRepresentationOption: config.jpegQuality]
            guard let data = ciContext.jpegRepresentation(of: CIImage(cvPixelBuffer: buffer),
                                                          colorSpace: colorSpace, options: options) else {
                throw CaptureError.storageUnavailable("No se pudo codificar el JPEG")
            }
            try data.write(to: url)
            store.add(CandidateFrame(metadata: metadata, imageURL: url, quality: quality, zone: zone))
            report(.accepted(metadata))
        } catch {
            try? FileManager.default.removeItem(at: url)
            report(.failure(.storageUnavailable(error.localizedDescription)))
        }
    }

    private func publishStats(force: Bool) {
        let s = lock.withLock { (received, dropped, tracking) }
        // ~2 actualizaciones de UI por segundo a 60 fps.
        guard force || s.0 % 30 == 0 else { return }
        report(.stats(received: s.0, dropped: s.1, tracking: s.2, snapshot: selector.snapshot))
    }

    /// Plano de luminancia reducido por muestreo (vecino más cercano).
    private static func lumaThumbnail(_ buffer: CVPixelBuffer, width: Int) -> ([UInt8], Int, Int) {
        CVPixelBufferLockBaseAddress(buffer, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(buffer, .readOnly) }
        let srcW = CVPixelBufferGetWidthOfPlane(buffer, 0)
        let srcH = CVPixelBufferGetHeightOfPlane(buffer, 0)
        let stride = CVPixelBufferGetBytesPerRowOfPlane(buffer, 0)
        let base = CVPixelBufferGetBaseAddressOfPlane(buffer, 0)!.assumingMemoryBound(to: UInt8.self)
        let w = min(width, srcW)
        let h = max(3, srcH * w / srcW)
        var out = [UInt8](repeating: 0, count: w * h)
        for y in 0..<h {
            let sy = y * srcH / h
            for x in 0..<w { out[y * w + x] = base[sy * stride + x * srcW / w] }
        }
        return (out, w, h)
    }

    private static func metadata(from frame: ARFrame, trackingState: String) -> CapturedFrameMetadata {
        let t = frame.camera.transform
        let k = frame.camera.intrinsics
        return CapturedFrameMetadata(
            frameID: UUID(),
            timestamp: frame.timestamp,
            cameraTransform: [t.columns.0, t.columns.1, t.columns.2, t.columns.3].flatMap { [$0.x, $0.y, $0.z, $0.w] },
            intrinsics: [k.columns.0, k.columns.1, k.columns.2].flatMap { [$0.x, $0.y, $0.z] },
            imageWidth: CVPixelBufferGetWidth(frame.capturedImage),
            imageHeight: CVPixelBufferGetHeight(frame.capturedImage),
            trackingState: trackingState,
            orientation: "landscape_right"
        )
    }

    private static func trackingName(_ state: ARCamera.TrackingState) -> String {
        switch state {
        case .normal: return "normal"
        case .notAvailable: return "not_available"
        case .limited(let reason):
            switch reason {
            case .initializing: return "limited_initializing"
            case .excessiveMotion: return "limited_excessive_motion"
            case .insufficientFeatures: return "limited_insufficient_features"
            case .relocalizing: return "limited_relocalizing"
            @unknown default: return "limited_unknown"
            }
        }
    }
}

/// Preview que muestra la `ARSession` existente; no abre otra sesión.
struct ARPreviewView: UIViewRepresentable {
    let session: ARSession
    let coverage: CoverageOverlay

    func makeUIView(context: Context) -> ARSCNView {
        let view = ARSCNView()
        view.session = session
        view.delegate = coverage
        return view
    }

    func updateUIView(_ uiView: ARSCNView, context: Context) {}
}
#endif
