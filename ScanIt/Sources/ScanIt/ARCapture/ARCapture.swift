import Foundation

/// Metadatos que se conservan por frame aceptado (spec 01). Las matrices se
/// guardan en el orden column-major de `simd_float4x4` / `simd_float3x3`,
/// tal como las entrega ARKit, sin conversión de ejes. La conversión
/// ARKit → COLMAP/OpenCV se documenta en el contrato del paquete de captura.
struct CapturedFrameMetadata: Sendable {
    let frameID: UUID
    let timestamp: TimeInterval
    /// `ARCamera.transform`, 16 floats column-major.
    let cameraTransform: [Float]
    /// `ARCamera.intrinsics`, 9 floats column-major.
    let intrinsics: [Float]
    let imageWidth: Int
    let imageHeight: Int
    let trackingState: String
}

/// Contrato de captura sobre una única `ARSession`. La implementación llega
/// en la Task 003; no debe crearse una `AVCaptureSession` paralela.
@MainActor
protocol FrameCapturing: AnyObject {
    func start() throws
    func stop()
}
