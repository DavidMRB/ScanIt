import SwiftUI

struct ContentView: View {
    @State private var session = ScanSession()
    #if os(iOS)
    @State private var capture = ARFrameCapture()
    #endif

    var body: some View {
        switch session.phase {
        case .start:
            VStack(spacing: 16) {
                Text("ScanIt").font(.largeTitle)
                Button("Nuevo escaneo") { session.advance() }
                    .buttonStyle(.borderedProminent)
            }
            .padding()
        case .metricReference:
            MetricReferenceView(reference: session.metricReference) { session.advance() }
        case .guidedCapture:
            VStack(spacing: 16) {
                ReferenceCaptureNotice(decision: session.metricReference.decision)
                #if os(iOS)
                captureGuidedPanel
                #endif
            }
            .padding()
        default:
            // Revisión, subida, procesamiento y resultado: tasks 006d en adelante.
            Text(session.phase.rawValue).padding()
        }
    }

    #if os(iOS)
    /// Captura guiada provisional (Task 005); la navegación entre fases y la
    /// revisión llegan con las tasks de integración.
    private var captureGuidedPanel: some View {
        let g = capture.guidance.snapshot
        return VStack(spacing: 8) {
            ARPreviewView(session: capture.session)
                .frame(height: 320)
            Text(instructionText(g.instruction, canFinish: g.canFinish))
                .font(.headline)
            Text("aceptados: \(g.acceptedCount) · rechazados: \(g.rejectedCount) · en cola descartados: \(capture.droppedFrameCount)")
            Text("zona: \(g.currentZone) · tracking: \(capture.trackingState)")
            Text("paredes: \(g.wallSectorCounts.map(String.init).joined(separator: " ")) · suelo: \(g.floorCount) · techo: \(g.ceilingCount)")
            if let error = capture.lastError {
                Text("error: \(String(describing: error))").foregroundStyle(.red)
            }
            if !capture.isRunning && !g.canFinish && g.acceptedCount > 0 {
                Text("Captura insuficiente: \(g.insufficiencies.count) requisitos pendientes")
                    .foregroundStyle(.orange)
            }
            Button(capture.isRunning ? "Terminar captura" : "Iniciar captura") {
                if capture.isRunning {
                    capture.stop()
                } else {
                    capture.requiresHeight = session.requiresHeight
                    Task { try? await capture.start() }
                }
            }
            .buttonStyle(.borderedProminent)
        }
        .font(.footnote.monospaced())
    }

    private func instructionText(_ instruction: GuidanceInstruction?, canFinish: Bool) -> String {
        if canFinish { return "Cobertura suficiente: puedes terminar" }
        switch instruction {
        case .focusCurrentWall: return "Enfoca la pared actual"
        case .moveSlowlySideways: return "Muévete lentamente hacia un lado"
        case .approachCorner: return "Acércate a la esquina"
        case .turnToNextWall: return "Gira hacia la siguiente pared"
        case .coverFloor: return "Cubre el suelo"
        case .coverCeiling: return "Cubre el techo"
        case .revisitUncoveredZone: return "Vuelve a una zona con poca cobertura"
        case nil: return "Pulsa iniciar y recorre la habitación"
        }
    }
    #endif
}
