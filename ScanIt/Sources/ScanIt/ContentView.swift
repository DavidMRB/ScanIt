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
                startScreen
            case .metricReference:
                MetricReferenceView(reference: session.metricReference) { session.advance() }
            case .guidedCapture:
                #if os(iOS)
                captureScreen
                #else
                EmptyView()
                #endif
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
        .scanItScreen()
        // Los diseños son solo en claro: se fija para que la paleta no dependa del modo del sistema.
        .preferredColorScheme(.light)
    }

    /// Inicio (diseño «Inicio»). No hay lista de espacios guardados: no está en el MVP.
    private var startScreen: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                ScanItHeader(subtitle: "Inicio")
                StatusChip(text: "Fotogrametría · referencia ArUco", tone: .info)
                ScreenTitle(title: "Tu espacio, en 3D.",
                            subtitle: "Escanea una habitación y conviértela en un modelo que puedes explorar y medir.")
                VStack(spacing: 16) {
                    Image(systemName: "cube.transparent")
                        .font(.system(size: 72, weight: .ultraLight))
                        .foregroundStyle(Theme.primary)
                        .frame(maxWidth: .infinity, minHeight: 150)
                        .background(Theme.tile, in: RoundedRectangle(cornerRadius: Theme.corner))
                        .accessibilityHidden(true)
                    Button { session.advance() } label: {
                        Label("Nuevo escaneo", systemImage: "viewfinder")
                    }
                    .buttonStyle(.scanItPrimary)
                }
                .scanItCard()
                VStack(alignment: .leading, spacing: 12) {
                    Text("Cómo funciona").font(Theme.serif(.title3, weight: .bold))
                    startStep("1", "Prepara la referencia", "Imprime los marcadores ArUco y mide su lado real.")
                    startStep("2", "Recorre el espacio", "Graba los marcadores y después las paredes, el suelo y el techo.")
                    startStep("3", "Explora y mide", "El modelo 3D se reconstruye en tu PC y se abre en el visor.")
                }
                .scanItCard()
                ServerSettingsView()
                    .scanItCard()
            }
            .padding()
        }
    }

    private func startStep(_ number: String, _ title: String, _ detail: String) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Text(number)
                .font(Theme.serif(.subheadline, weight: .bold))
                .foregroundStyle(Theme.primary)
                .frame(width: 28, height: 28)
                .background(Theme.chip, in: RoundedRectangle(cornerRadius: 8))
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(Theme.serif(.body, weight: .semibold))
                Text(detail).font(Theme.serif(.footnote)).foregroundStyle(Theme.muted)
            }
        }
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
    /// Captura guiada (Task 005) con el aspecto de «Captura AR en vivo»: cámara a pantalla
    /// completa, barra de contadores arriba y tarjeta de guía abajo. "Revisar y enviar" pasa a la
    /// revisión (006d) solo con la cobertura heurística suficiente. Con "Usar referencia" hay dos
    /// etapas en la misma `ARSession`: marcadores ArUco y después la habitación.
    private var captureScreen: some View {
        let g = capture.guidance.snapshot
        let usesReference = session.metricReference.decision == .useReference
        // Antes de iniciar, el snapshot aún no refleja la etapa inicial.
        let inReferenceStage = usesReference && (capture.isRunning || g.acceptedCount > 0 ? g.stage == .reference : true)
        return VStack(spacing: 0) {
            ScanItHeader(subtitle: "Escanear")
                .padding(.horizontal)
                .padding(.vertical, 8)
            ZStack {
                ARPreviewView(session: capture.session)
                    .background(Theme.dark)
                VStack(spacing: 0) {
                    captureStatsBar(g)
                    Spacer(minLength: 0)
                    captureGuideCard(g, usesReference: usesReference, inReferenceStage: inReferenceStage)
                }
                .padding(8)
            }
        }
    }

    /// Estado y contadores sobre la cámara. Solo muestra datos reales de la captura.
    private func captureStatsBar(_ g: GuidanceSnapshot) -> some View {
        VStack(spacing: 8) {
            HStack {
                Label(capture.isRunning ? "Escaneando" : "Listo", systemImage: "circle.fill")
                    .font(Theme.serif(.caption, weight: .bold))
                    .foregroundStyle(capture.isRunning ? Theme.primarySoft : Color.white.opacity(0.7))
                Spacer()
                Text("tracking: \(capture.trackingState)")
                    .font(.caption2.monospaced())
                    .foregroundStyle(Color.white.opacity(0.8))
            }
            HStack {
                statColumn("Aceptados", "\(g.acceptedCount)")
                statColumn("Rechazados", "\(g.rejectedCount)")
                statColumn("Zona", CaptureZone.displayName(g.currentZone))
            }
        }
        .padding(12)
        .background(Theme.dark.opacity(0.75), in: RoundedRectangle(cornerRadius: Theme.corner))
    }

    private func statColumn(_ label: String, _ value: String) -> some View {
        VStack(spacing: 2) {
            Text(label.uppercased())
                .font(Theme.serif(.caption2, weight: .bold))
                .tracking(0.8)
                .foregroundStyle(Color.white.opacity(0.7))
            Text(value)
                .font(Theme.serif(.headline, weight: .semibold))
                .foregroundStyle(Color.white)
                .minimumScaleFactor(0.7)
                .lineLimit(1)
        }
        .frame(maxWidth: .infinity)
    }

    private func captureGuideCard(_ g: GuidanceSnapshot, usesReference: Bool, inReferenceStage: Bool) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            ScrollView {
                VStack(alignment: .leading, spacing: 10) {
                    // Con referencia, las etapas (marcadores → habitación) las muestra el panel.
                    if usesReference {
                        if inReferenceStage {
                            ReferenceStageHeader(snapshot: g)
                        } else {
                            RoomStageHeader()
                        }
                    } else {
                        ReferenceCaptureNotice(decision: session.metricReference.decision)
                    }
                    HStack(spacing: 12) {
                        Image(systemName: "location.north.circle")
                            .font(.title3)
                            .foregroundStyle(Theme.primary)
                            .frame(width: 40, height: 40)
                            .background(Theme.chip, in: RoundedRectangle(cornerRadius: 10))
                        Text(instructionText(g.instruction, canFinish: g.canFinish))
                            .font(Theme.serif(.headline))
                    }
                    if !inReferenceStage {
                        sectorCoverage(g)
                    }
                    Text("en cola descartados: \(capture.droppedFrameCount)")
                        .font(.caption2.monospaced())
                        .foregroundStyle(Theme.muted)
                    if let error = capture.lastError {
                        Text("error: \(String(describing: error))")
                            .font(Theme.serif(.footnote))
                            .foregroundStyle(Theme.danger)
                    }
                    if !capture.isRunning && !g.canFinish && g.acceptedCount > 0 {
                        Text("Captura insuficiente: \(g.insufficiencies.count) requisitos pendientes")
                            .font(Theme.serif(.footnote, weight: .semibold))
                            .foregroundStyle(Theme.warn)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(maxHeight: 240)
            if capture.isRunning && inReferenceStage {
                Button("Continuar con la habitación") { capture.beginRoomStage() }
                    .buttonStyle(.scanItPrimary)
                    .disabled(!g.canContinueToRoom)
            }
            // En la etapa de marcadores la acción principal es "Continuar con la habitación".
            if capture.isRunning && inReferenceStage {
                startStopButton(usesReference: usesReference).buttonStyle(.scanItSecondary)
            } else {
                startStopButton(usesReference: usesReference).buttonStyle(.scanItPrimary)
            }
            if !capture.isRunning && g.canFinish {
                Button("Revisar y enviar") { session.advance() }
                    .buttonStyle(.scanItSecondary)
            }
        }
        .padding(14)
        .background(Color.white, in: RoundedRectangle(cornerRadius: Theme.corner + 4))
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
        return VStack(alignment: .leading, spacing: 2) {
            Text("sectores (\(degrees)° c/u): \(sectors)")
            Text("suelo: \(g.floorCount) · techo: \(g.ceilingCount)")
            Text("Los sectores son direcciones hacia donde apunta el iPhone, no paredes.")
                .font(.caption2)
                .foregroundStyle(Theme.muted)
        }
        .font(.caption.monospaced())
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
