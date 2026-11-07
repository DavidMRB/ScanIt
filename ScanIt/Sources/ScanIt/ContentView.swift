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
                ScrollView {
                    VStack(spacing: 24) {
                        Text("ScanIt").font(.largeTitle)
                        Button("Nuevo escaneo") { session.advance() }
                            .buttonStyle(.borderedProminent)
                        Divider()
                        ServerSettingsView()
                    }
                    .padding()
                }
            case .metricReference:
                MetricReferenceView(reference: session.metricReference) { session.advance() }
            case .guidedCapture:
                ScrollView {
                    VStack(spacing: 16) {
                        // Con referencia, las etapas (marcadores → habitación) las muestra el panel.
                        if session.metricReference.decision != .useReference {
                            ReferenceCaptureNotice(decision: session.metricReference.decision)
                        }
                        #if os(iOS)
                        captureGuidedPanel
                        #endif
                    }
                    .padding()
                }
            case .review:
                #if os(iOS)
                ReviewView(frames: capture.acceptedFrames, decision: session.metricReference.decision,
                           onConfirm: { mode, alignWalls in submit(mode: mode, alignWalls: alignWalls) }, onDiscard: repeatCapture)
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
    /// Confirma la revisión: sube los frames aceptados y sigue el job con el modo de modelo elegido.
    private func submit(mode: ModelMode, alignWalls: Bool) {
        flow.start(frames: capture.acceptedFrames, reference: session.metricReference, mode: mode,
                   alignWalls: alignWalls)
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
    /// solo con la cobertura heurística suficiente. Con "Usar referencia" hay dos
    /// etapas en la misma `ARSession`: marcadores ArUco y después la habitación.
    private var captureGuidedPanel: some View {
        let g = capture.guidance.snapshot
        let usesReference = session.metricReference.decision == .useReference
        // Antes de iniciar, el snapshot aún no refleja la etapa inicial.
        let inReferenceStage = usesReference && (capture.isRunning || g.acceptedCount > 0 ? g.stage == .reference : true)
        return VStack(spacing: 8) {
            if usesReference {
                if inReferenceStage {
                    ReferenceStageHeader(snapshot: g)
                } else {
                    RoomStageHeader()
                }
            }
            ARPreviewView(session: capture.session)
                .frame(height: 320)
            Text(instructionText(g.instruction, canFinish: g.canFinish))
                .font(.headline)
            Text("aceptados: \(g.acceptedCount) · rechazados: \(g.rejectedCount) · en cola descartados: \(capture.droppedFrameCount)")
            Text("zona: \(CaptureZone.displayName(g.currentZone)) · tracking: \(capture.trackingState)")
            if !inReferenceStage {
                sectorCoverage(g)
            }
            if let error = capture.lastError {
                Text("error: \(String(describing: error))").foregroundStyle(.red)
            }
            if !capture.isRunning && !g.canFinish && g.acceptedCount > 0 {
                Text("Captura insuficiente: \(g.insufficiencies.count) requisitos pendientes")
                    .foregroundStyle(.orange)
            }
            if capture.isRunning && inReferenceStage {
                Button("Continuar con la habitación") { capture.beginRoomStage() }
                    .buttonStyle(.borderedProminent)
                    .disabled(!g.canContinueToRoom)
            }
            // En la etapa de marcadores la acción principal es "Continuar con la habitación".
            if capture.isRunning && inReferenceStage {
                startStopButton(usesReference: usesReference).buttonStyle(.bordered)
            } else {
                startStopButton(usesReference: usesReference).buttonStyle(.borderedProminent)
            }
            if !capture.isRunning && g.canFinish {
                Button("Revisar y enviar") { session.advance() }
                    .buttonStyle(.bordered)
            }
        }
        .font(.footnote.monospaced())
    }

    private func startStopButton(usesReference: Bool) -> some View {
        Button(capture.isRunning ? "Terminar captura" : "Iniciar captura") {
            if capture.isRunning {
                capture.stop()
            } else {
                capture.requiresHeight = session.requiresHeight
                capture.startsWithReference = usesReference
                Task { try? await capture.start() }
            }
        }
    }

    /// Cobertura por sectores de orientación (no son paredes: el iPhone no las detecta).
    private func sectorCoverage(_ g: GuidanceSnapshot) -> some View {
        let degrees = g.wallSectorCounts.isEmpty ? 0 : 360 / g.wallSectorCounts.count
        let sectors = g.wallSectorCounts.enumerated().map { "\($0.offset + 1):\($0.element)" }.joined(separator: " ")
        return VStack(spacing: 2) {
            Text("sectores (\(degrees)° c/u): \(sectors)")
            Text("suelo: \(g.floorCount) · techo: \(g.ceilingCount)")
            Text("Los sectores son direcciones hacia donde apunta el iPhone, no paredes.")
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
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
        case .captureReferenceMarkers: return "Enfoca los marcadores 0 y 1 desde varios ángulos"
        case .continueToRoom: return "Marcadores capturados: continúa con la habitación"
        case nil: return "Pulsa iniciar y recorre la habitación"
        }
    }
    #endif
}
