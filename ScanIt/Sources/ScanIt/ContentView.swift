import SwiftUI

struct ContentView: View {
    @State private var session = ScanSession()
    @State private var flow = ScanProcessingFlow()
    #if os(iOS)
    @State private var capture = ARFrameCapture()
    #endif

    var body: some View {
        Group {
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
            case .review:
                #if os(iOS)
                ReviewView(frames: capture.acceptedFrames, decision: session.metricReference.decision,
                           onConfirm: submit, onDiscard: repeatCapture)
                #else
                EmptyView()
                #endif
            case .upload:
                UploadView(flow: flow, onRepeatCapture: repeatCapture)
            case .processing:
                ProcessingView(flow: flow, onRepeatCapture: repeatCapture)
            case .result:
                ResultView(flow: flow, onFinish: restart)
            }
        }
        // En el contenedor (no en cada vista) para no perder cambios de etapa
        // que ocurran justo al cambiar de fase.
        .onChange(of: flow.step) { _, step in advanceSession(for: step) }
    }

    #if os(iOS)
    /// Confirma la revisión: sube los frames aceptados y sigue el job.
    private func submit() {
        flow.start(frames: capture.acceptedFrames, reference: session.metricReference)
        session.move(to: .upload)
    }
    #endif

    /// Repite el recorrido conservando la referencia elegida. Un escaneo ya
    /// creado en el backend queda huérfano: el mundo de ARKit se reinicia en
    /// cada sesión, así que el recorrido nuevo necesita un `scan_id` nuevo.
    private func repeatCapture() {
        flow.reset()
        session.restartCapture()
    }

    /// Vuelve al inicio con un escaneo completamente nuevo.
    private func restart() {
        flow.reset()
        session.reset()
    }

    /// Mantiene la fase de UX sincronizada con la etapa del flujo de envío:
    /// subida → procesamiento → resultado.
    private func advanceSession(for step: FlowStep) {
        switch step {
        case .startingJob, .processing: session.move(to: .processing)
        case .finished: session.move(to: .result)
        default: break
        }
    }

    #if os(iOS)
    /// Captura guiada (Task 005). "Revisar y enviar" pasa a la revisión (006d)
    /// solo con la cobertura heurística suficiente.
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
            if !capture.isRunning && g.canFinish {
                Button("Revisar y enviar") { session.advance() }
                    .buttonStyle(.bordered)
            }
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
