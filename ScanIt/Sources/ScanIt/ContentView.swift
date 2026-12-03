import SwiftUI
#if os(iOS)
import UIKit
#endif

struct ContentView: View {
    @State private var session = ScanSession()
    @State private var flow = ScanProcessingFlow()
    #if os(iOS)
    @Environment(\.scenePhase) private var scenePhase
    @State private var capture = ARFrameCapture()
    @State private var showTechnicalDetails = false
    @State private var guideCollapsed = false
    @State private var confirmLeaveCapture = false
    @State private var showsScanLibrary = false
    @State private var showsWebApproval = false
    #endif

    var body: some View {
        currentScreen
        // En el contenedor (no en cada vista) para no perder cambios de etapa
        // que ocurran justo al cambiar de fase.
        .onChange(of: flow.step) { _, step in advanceSession(for: step) }
        .environment(\.scanItBack, session.previousPhase == nil ? nil : { requestBack() })
        #if os(iOS)
        .onChange(of: keepsScreenAwake, initial: true) { _, keepAwake in
            UIApplication.shared.isIdleTimerDisabled = keepAwake
        }
        .onDisappear {
            UIApplication.shared.isIdleTimerDisabled = false
        }
        .sheet(isPresented: $showsWebApproval) {
            OwnerApprovalView(configuration: nil)
        }
        .confirmationDialog("¿Salir de la captura?", isPresented: $confirmLeaveCapture, titleVisibility: .visible) {
            Button("Salir y descartar", role: .destructive) { leaveCapture() }
            Button("Seguir escaneando", role: .cancel) {}
        } message: {
            Text("Los frames capturados hasta ahora se perderán.")
        }
        #endif
        .scanItScreen()
        // Los diseños son solo en claro: se fija para que la paleta no dependa del modo del sistema.
        .preferredColorScheme(.light)
    }

    @ViewBuilder
    private var currentScreen: some View {
        switch session.phase {
        case .start:
            #if os(iOS)
            if showsScanLibrary {
                ScanLibraryView(library: flow.library) { showsScanLibrary = false }
            } else {
                startScreen
            }
            #else
            startScreen
            #endif
        case .metricReference:
            MetricReferenceView(reference: session.metricReference) {
                if flow.captureNeedsMoreFrames { flow.reset() }
                session.advance()
            }
        case .guidedCapture:
            #if os(iOS)
            captureScreen
            #else
            EmptyView()
            #endif
        case .review:
            #if os(iOS)
            reviewScreen
            #else
            EmptyView()
            #endif
        case .upload:
            UploadView(flow: flow, onRepeatCapture: repeatCapture)
        case .processing:
            ProcessingView(flow: flow, onRepeatCapture: repeatCapture, onContinueCapture: continueCapture,
                           onAbandonCapture: restart)
        case .result:
            ResultView(flow: flow, onFinish: restart)
        }
    }

    #if os(iOS)
    private var keepsScreenAwake: Bool {
        guard scenePhase == .active else { return false }
        if session.phase == .guidedCapture { return capture.isRunning }
        switch flow.step {
        case .preparing, .uploadingCheckSubset, .uploading, .startingJob, .processing:
            return true
        case .idle, .referenceReview, .finished, .failed:
            return false
        }
    }

    private var reviewScreen: ReviewView {
        let continuing = flow.captureNeedsMoreFrames
        let continueAction: (() -> Void)?
        if continuing {
            continueAction = { continueCapture() }
        } else {
            continueAction = nil
        }
        return ReviewView(frames: capture.acceptedFrames, decision: session.metricReference.decision,
                          previousAttemptFrameCount: continuing ? flow.totalCount : nil,
                          mode: flow.modelMode, roomShape: flow.roomShape,
                          onConfirm: { mode, roomShape in
                              submit(mode: mode, roomShape: roomShape)
                          },
                          onContinueCapture: continueAction,
                          onDiscard: {
                              if continuing { restart() } else { repeatCapture() }
                          })
    }
    #endif

    /// Inicio y entrada al historial local de este iPhone.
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
                    #if os(iOS)
                    Button { showsScanLibrary = true } label: {
                        Label("Mis escaneos", systemImage: "square.stack.3d.up")
                    }
                    .buttonStyle(.scanItSecondary)
                    Button { showsWebApproval = true } label: {
                        Label("Autorizar edición web", systemImage: "qrcode.viewfinder")
                    }
                    .buttonStyle(.scanItSecondary)
                    #endif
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
                #if os(iOS)
                DeviceKeySettingsView()
                    .scanItCard()
                #endif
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

    /// «Atrás» de la barra superior. En la captura con frames pide confirmación.
    private func requestBack() {
        #if os(iOS)
        if session.phase == .guidedCapture, capture.isRunning || !capture.acceptedFrames.isEmpty {
            confirmLeaveCapture = true
            return
        }
        #endif
        session.goBack()
    }

    #if os(iOS)
    /// Sale de la captura: detiene la sesión de cámara y vuelve a la fase anterior.
    private func leaveCapture() {
        if capture.isRunning { capture.stop() }
        session.goBack()
    }

    /// Confirma la revisión: sube los frames aceptados y sigue el job con el modo de modelo elegido.
    private func submit(mode: ModelMode, roomShape: RoomShape) {
        flow.start(frames: capture.acceptedFrames, reference: session.metricReference, mode: mode,
                   roomShape: roomShape)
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

    private func continueCapture() {
        #if os(iOS)
        guard flow.captureNeedsMoreFrames else { return }
        capture.resume(additionalPass: session.phase == .processing)
        session.continueCapture()
        #endif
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
                ARPreviewView(session: capture.session, coverage: capture.coverage)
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
                // Los sectores solo cuentan en la etapa de habitación.
                if g.stage == .room && !g.wallSectorCounts.isEmpty {
                    CoverageMapView(snapshot: g, compact: true)
                }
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
        // La tarjeta mide lo que ocupa su contenido. Solo si no cabe en 240 pt (p. ej. con los
        // detalles desplegados) pasa a ser desplazable; así no queda espacio en blanco.
        let info = VStack(alignment: .leading, spacing: 10) {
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
                    technicalDetails(g, showCoverage: !inReferenceStage)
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
        if guideCollapsed {
            return AnyView(collapsedGuideBar(g, usesReference: usesReference, inReferenceStage: inReferenceStage))
        }
        return AnyView(VStack(alignment: .leading, spacing: 10) {
            Button { withAnimation(.snappy) { guideCollapsed = true } } label: {
                Image(systemName: "chevron.compact.down")
                    .font(.title3)
                    .foregroundStyle(Theme.muted)
                    .frame(maxWidth: .infinity, minHeight: 24)
            }
            .accessibilityLabel("Ocultar guía")
            ViewThatFits(in: .vertical) {
                info
                ScrollView { info }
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
        .background(Color.white, in: RoundedRectangle(cornerRadius: Theme.corner + 4)))
    }

    /// Guía plegada: solo el botón para desplegarla y el de iniciar/terminar, para ver más cámara.
    private func collapsedGuideBar(_ g: GuidanceSnapshot, usesReference: Bool, inReferenceStage: Bool) -> some View {
        VStack(spacing: 8) {
            if capture.isRunning && inReferenceStage {
                Button("Continuar con la habitación") { capture.beginRoomStage() }
                    .buttonStyle(.scanItPrimary)
                    .disabled(!g.canContinueToRoom)
            }
            HStack(spacing: 10) {
                Button { withAnimation(.snappy) { guideCollapsed = false } } label: {
                    Image(systemName: "chevron.compact.up")
                        .font(.title3)
                        .foregroundStyle(Theme.primary)
                        .frame(width: 48, height: 48)
                        .background(Theme.chip, in: RoundedRectangle(cornerRadius: Theme.corner))
                }
                .accessibilityLabel("Mostrar guía")
                if capture.isRunning && inReferenceStage {
                    startStopButton(usesReference: usesReference).buttonStyle(.scanItSecondary)
                } else {
                    startStopButton(usesReference: usesReference).buttonStyle(.scanItPrimary)
                }
            }
            if !capture.isRunning && g.canFinish {
                Button("Revisar y enviar") { session.advance() }
                    .buttonStyle(.scanItSecondary)
            }
        }
        .padding(10)
        .background(Color.white, in: RoundedRectangle(cornerRadius: Theme.corner + 4))
    }

    private func startStopButton(usesReference: Bool) -> some View {
        let startLabel = flow.captureNeedsMoreFrames ? "Seguir escaneando" : "Iniciar captura"
        return Button(capture.isRunning ? "Terminar captura" : startLabel) {
            if capture.isRunning {
                capture.stop()
            } else if flow.captureNeedsMoreFrames {
                capture.resume()
            } else {
                capture.requiresHeight = session.requiresHeight
                capture.startsWithReference = usesReference
                Task { try? await capture.start() }
            }
        }
    }

    /// Datos de diagnóstico, ocultos por defecto: el recorrido se guía con el texto y el
    /// color de la cámara. Se despliegan solo si el usuario los pide.
    private func technicalDetails(_ g: GuidanceSnapshot, showCoverage: Bool) -> some View {
        DisclosureGroup("Detalles técnicos", isExpanded: $showTechnicalDetails) {
            VStack(alignment: .leading, spacing: 6) {
                if showCoverage {
                    sectorCoverage(g)
                    let d = capture.coverage.diagnostics
                    Text("planos: \(d.planeAnchors) · celdas pintadas: \(d.paintedCells) · rayos con impacto: \(d.lastRayHits)/\(d.lastRays)")
                        .font(.caption.monospaced())
                }
                Text("en cola descartados: \(capture.droppedFrameCount)")
                    .font(.caption.monospaced())
            }
            .padding(.top, 6)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .font(Theme.serif(.footnote, weight: .semibold))
        .foregroundStyle(Theme.muted)
        .tint(Theme.muted)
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
