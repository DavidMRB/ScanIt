#if os(iOS)
import ARKit
import AVFoundation
import CoreImage
import Observation
import SwiftUI

/// Captura continua sobre una única `ARSession`: la misma sesión alimenta el
/// preview (`ARPreviewView`) y los frames candidatos. No existe
/// `AVCaptureSession`; `AVCaptureDevice` solo se usa para el permiso.
///
/// Los frames llegan en una cola serie propia (no la principal). La
/// codificación JPEG ocurre en otra cola, con tope de trabajos simultáneos.
@MainActor
@Observable
final class ARFrameCapture: FrameCapturing {
    let session = ARSession()
    let configuration: CaptureConfiguration

    private(set) var isRunning = false
    private(set) var receivedFrameCount = 0
    private(set) var candidateCount = 0
    private(set) var droppedFrameCount = 0
    private(set) var trackingState = "not_available"
    private(set) var lastError: CaptureError?

    @ObservationIgnored private var ingestor: FrameIngestor?

    init(configuration: CaptureConfiguration = CaptureConfiguration()) {
        self.configuration = configuration
    }

    var candidates: [CandidateFrame] { ingestor?.store.candidates ?? [] }

    func start() async throws {
        lastError = nil
        do {
            try await requireCameraPermission()
            guard ARWorldTrackingConfiguration.isSupported else {
                throw CaptureError.worldTrackingUnsupported
            }
            ingestor?.store.removeAll()
            let ingestor = try FrameIngestor(configuration: configuration) { [weak self] event in
                Task { @MainActor in self?.apply(event) }
            }
            self.ingestor = ingestor
            receivedFrameCount = 0
            candidateCount = 0
            droppedFrameCount = 0
            session.delegate = ingestor
            session.delegateQueue = ingestor.queue
            session.run(ARWorldTrackingConfiguration(), options: [.resetTracking, .removeExistingAnchors])
            isRunning = true
        } catch let error as CaptureError {
            lastError = error
            throw error
        }
    }

    func stop() {
        session.pause()
        isRunning = false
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
        case .stats(let received, let candidates, let dropped, let tracking):
            receivedFrameCount = received
            candidateCount = candidates
            droppedFrameCount = dropped
            trackingState = tracking
        case .failure(let error):
            lastError = error
            if case .sessionFailed = error { isRunning = false }
        }
    }
}

/// Receptor de `ARFrame` fuera del hilo principal.
private final class FrameIngestor: NSObject, ARSessionDelegate, @unchecked Sendable {
    enum Event: Sendable {
        case stats(received: Int, candidates: Int, dropped: Int, tracking: String)
        case failure(CaptureError)
    }

    let queue = DispatchQueue(label: "scanit.arcapture.frames", qos: .userInitiated)
    let store: CandidateFrameStore
    private let config: CaptureConfiguration
    private let report: @Sendable (Event) -> Void
    private let encoder = DispatchQueue(label: "scanit.arcapture.encode", qos: .utility, attributes: .concurrent)
    private let ciContext = CIContext()
    private let lock = NSLock()
    private var received = 0
    private var dropped = 0
    private var inFlight = 0
    private var lastCandidateTimestamp: TimeInterval = -.infinity
    private var tracking = "not_available"

    init(configuration: CaptureConfiguration, report: @escaping @Sendable (Event) -> Void) throws {
        config = configuration
        self.report = report
        store = try CandidateFrameStore(maxStored: configuration.maxStoredCandidates)
        super.init()
    }

    func session(_ session: ARSession, didUpdate frame: ARFrame) {
        let state = Self.trackingName(frame.camera.trackingState)
        let take: Bool = lock.withLock {
            received += 1
            tracking = state
            guard frame.timestamp - lastCandidateTimestamp >= config.candidateInterval else { return false }
            guard inFlight < config.maxInFlightWrites else {
                dropped += 1
                return false
            }
            lastCandidateTimestamp = frame.timestamp
            inFlight += 1
            return true
        }
        if take {
            // Metadatos e imagen salen del mismo ARFrame. El pixel buffer se
            // retiene solo durante la codificación para no agotar el pool de ARKit.
            let metadata = Self.metadata(from: frame, trackingState: state)
            nonisolated(unsafe) let buffer = frame.capturedImage
            encoder.async { [self] in
                write(buffer, metadata: metadata)
            }
        }
        publishStats()
    }

    func session(_ session: ARSession, didFailWithError error: Error) {
        report(.failure(.sessionFailed(error.localizedDescription)))
    }

    private func write(_ buffer: CVPixelBuffer, metadata: CapturedFrameMetadata) {
        defer { lock.withLock { inFlight -= 1 } }
        let url = store.imageURL(for: metadata.frameID)
        do {
            guard let colorSpace = CGColorSpace(name: CGColorSpace.sRGB) else {
                throw CaptureError.storageUnavailable("sRGB no disponible")
            }
            let options = [kCGImageDestinationLossyCompressionQuality as CIImageRepresentationOption: config.jpegQuality]
            let data = try ciContext.jpegRepresentation(of: CIImage(cvPixelBuffer: buffer),
                                                        colorSpace: colorSpace, options: options)
            try data.write(to: url)
            if !store.add(CandidateFrame(metadata: metadata, imageURL: url)) {
                try? FileManager.default.removeItem(at: url)
            }
        } catch {
            try? FileManager.default.removeItem(at: url)
            report(.failure(.storageUnavailable(error.localizedDescription)))
        }
    }

    private func publishStats() {
        let snapshot = lock.withLock { (received, dropped, tracking) }
        // ~2 actualizaciones de UI por segundo a 60 fps.
        guard snapshot.0 % 30 == 0 else { return }
        report(.stats(received: snapshot.0, candidates: store.count,
                      dropped: snapshot.1 + store.rejectedCount, tracking: snapshot.2))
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

    func makeUIView(context: Context) -> ARSCNView {
        let view = ARSCNView()
        view.session = session
        return view
    }

    func updateUIView(_ uiView: ARSCNView, context: Context) {}
}
#endif
