import SwiftUI

struct ContentView: View {
    @State private var session = ScanSession()
    #if os(iOS)
    @State private var capture = ARFrameCapture()
    #endif

    var body: some View {
        VStack(spacing: 16) {
            Text("ScanIt")
                .font(.largeTitle)
            Text(session.phase.rawValue)
                .foregroundStyle(.secondary)
            #if os(iOS)
            captureDebugPanel
            #endif
        }
        .padding()
    }

    #if os(iOS)
    /// Panel de verificación de la Task 003; la UX de captura guiada es la Task 005.
    private var captureDebugPanel: some View {
        VStack(spacing: 8) {
            ARPreviewView(session: capture.session)
                .frame(height: 320)
            Text("frames: \(capture.receivedFrameCount) · candidatos: \(capture.candidateCount) · descartados: \(capture.droppedFrameCount)")
            Text("tracking: \(capture.trackingState)")
            if let error = capture.lastError {
                Text("error: \(String(describing: error))").foregroundStyle(.red)
            }
            Button(capture.isRunning ? "Detener" : "Iniciar captura") {
                if capture.isRunning {
                    capture.stop()
                } else {
                    Task { try? await capture.start() }
                }
            }
            .buttonStyle(.borderedProminent)
        }
        .font(.footnote.monospaced())
    }
    #endif
}
